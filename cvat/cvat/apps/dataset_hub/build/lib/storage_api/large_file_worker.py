"""Vòng lặp nền xử lý item vượt LARGE_FILE_THRESHOLD_BYTES.

Đây là nửa còn lại của việc tách đường ingest: db/ingest_sources.py loại item
lớn khỏi claim_source_items() (NiFi), file này nhặt chúng lên. Hai vế phải phủ
kín nhau — chồng nghĩa là NiFi và worker cùng tải một file, hở nghĩa là item
nằm im mãi không ai nhận.

Cùng khuôn với pii_scan_worker/prelabel_worker: một thread nền trong process
storage_api, giữ advisory lock để chỉ một instance chạy, poll Postgres nên tự
resume sau restart mà không cần hàng đợi riêng.

Việc nó làm cho mỗi item:

    tải song song theo dải byte  ──streaming──>  s3://…/raw/landing/…
    (large_file.download_to_s3, không chạm đĩa)
                  │
                  └─> báo landed/quarantined cho ingest_sources

Bung archive nằm ở archive_stream.py: đọc tuần tự từ S3 bằng ranged GET,
giải nén zstd theo dòng, đọc tar từng entry, land + commit theo lô. Không entry
nào ra đĩa và không tầng nào giữ quá một buffer nhỏ.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from datetime import UTC, datetime

from storage_api.archive_labels import extract_labels_from_archive
from storage_api.archive_stream import ArchiveStreamError, unpack_archive_to_dataset
from storage_api.database import DatabaseConnector
from storage_api.errors import AnnotationValidationError
from storage_api.ingest import maybe_trigger_huggingface_label_source
from storage_api.large_file import (
    LargeFileError,
    TransientLargeFileError,
    download_to_s3,
)
from storage_api.s3 import S3Connector, landing_key
from storage_api.settings import Settings

logger = logging.getLogger(__name__)

POLL_IDLE_SECONDS = 10.0
LOOP_ERROR_BACKOFF_SECONDS = 30.0

# Mỗi lượt chỉ nhận MỘT item. File lớn chiếm băng thông theo cách mà file nhỏ
# không: nhận hai item nghĩa là hai file cùng chia nhau đường mạng và cả hai
# cùng chậm đi, trong khi tổng thời gian không đổi. Xong hẳn một cái rồi sang
# cái kế tiếp cho ra kết quả dùng được sớm hơn.
ITEMS_PER_TICK = 1


def start_worker_thread(
    database: DatabaseConnector, s3: S3Connector, settings: Settings
) -> threading.Thread:
    thread = threading.Thread(
        target=_worker_loop,
        args=(database, s3, settings),
        name="large-file-worker",
        daemon=True,
    )
    thread.start()
    return thread


def _worker_loop(database: DatabaseConnector, s3: S3Connector, settings: Settings) -> None:
    # Đợi schema.sql của MỌI process xong trước khi chạm bảng. Không có rào
    # này, truy vấn đầu tiên của worker có thể khoá vòng với ALTER TABLE trong
    # open() của một process khác và giết cả tiến trình khởi động — xem
    # DatabaseConnector.wait_for_schema().
    database.wait_for_schema()
    lock_connection = None
    while lock_connection is None:
        lock_connection = database.try_acquire_large_file_worker_lock()
        if lock_connection is None:
            logger.info(
                "large file worker: instance khác đang giữ lock, thử lại sau %ss",
                POLL_IDLE_SECONDS,
            )
            time.sleep(POLL_IDLE_SECONDS)
    logger.info("large file worker: đã giữ advisory lock, bắt đầu vòng lặp")
    try:
        while True:
            try:
                if not _tick(database, s3, settings):
                    time.sleep(POLL_IDLE_SECONDS)
            except Exception:  # noqa: BLE001 — một lỗi lạ không được giết thread nền
                logger.exception(
                    "large file worker: lỗi trong vòng lặp, backoff %ss",
                    LOOP_ERROR_BACKOFF_SECONDS,
                )
                time.sleep(LOOP_ERROR_BACKOFF_SECONDS)
    finally:
        database.release_large_file_worker_lock(lock_connection)


def _tick(database: DatabaseConnector, s3: S3Connector, settings: Settings) -> bool:
    """True nếu có làm việc gì đó (gọi lại ngay), False nếu rỗng (ngủ)."""
    items = database.claim_large_file_items(ITEMS_PER_TICK)
    if not items:
        return False
    for item in items:
        _process(database, s3, settings, item)
    return True


def _process(
    database: DatabaseConnector, s3: S3Connector, settings: Settings, item: dict
) -> None:
    source_id = item["source_id"]
    item_index = int(item["item_index"])
    locator = str(item["locator"])
    fetch_url = (
        s3.presign_internal_get(str(item["bucket"]), locator)
        if item["kind"] == "s3" and item.get("bucket")
        else locator
    )
    size_bytes = item.get("size_bytes")
    # Token TẤT ĐỊNH theo (source_id, item_index), KHÔNG phải uuid4(): một
    # item được giao lại sau lỗi tạm phải land vào ĐÚNG key cũ. Nếu mỗi lượt
    # sinh key mới thì (a) lượt trước để lại một object mồ côi 68 GB nằm tính
    # tiền mãi, và (b) unpack_archive_to_dataset() nối lại theo archive_key,
    # nên key đổi là mất sạch phần đã bung. Cùng lý lẽ với _entry_token()
    # trong archive_stream.py.
    token = hashlib.sha256(f"{source_id}\x00{item_index}".encode()).hexdigest()[:32]
    key = landing_key(
        s3.raw_root,
        str(item["source_system"]),
        _filename_for(locator),
        _claim_moment(item),
        token,
    )

    def on_progress(done: int, total: int) -> None:
        # Ghi tiến độ VÀ làm mới claimed_at. Nhịp tim này là thứ giữ item khỏi
        # bị coi là chết trong lúc còn chạy — ngưỡng stale có trần 12 giờ, mà
        # một file rất lớn trên mạng chậm vẫn vượt được trần đó.
        database.record_large_file_progress(source_id, item_index, done)

    logger.info(
        "large file worker: bắt đầu tải",
        extra={"source_id": str(source_id), "item_index": item_index, "key": key},
    )
    try:
        written = download_to_s3(
            s3,
            fetch_url,
            s3.bucket,
            key,
            size_bytes=int(size_bytes) if size_bytes else None,
            workers=settings.large_file_workers,
            on_progress=on_progress,
        )
    except TransientLargeFileError as error:
        # Lỗi tạm (CDN 502, đứt kết nối): TRẢ item về hàng đợi thay vì
        # quarantine. claim_count đã tăng lúc claim nên vẫn có trần
        # MAX_CLAIMS_PER_ITEM; hết trần thì abandon_exhausted_source_items()
        # mới quarantine hẳn. Không có nhánh này thì một cơn nấc của bên kia
        # giết cả lượt tải 68 GB vĩnh viễn.
        database.release_source_item_claim(source_id, item_index)
        logger.warning(
            "large file worker: lỗi tạm thời, trả item về hàng đợi: %s",
            error,
            extra={"source_id": str(source_id), "item_index": item_index},
        )
        return
    except LargeFileError as error:
        database.mark_source_item_quarantined(source_id, item_index, str(error)[:500])
        logger.warning(
            "large file worker: nguồn từ chối",
            extra={"source_id": str(source_id), "item_index": item_index},
        )
        return
    except Exception as error:  # noqa: BLE001 — mọi lỗi khác cũng phải báo lại
        # Không báo lại thì item nằm 'claimed' cho tới khi quá hạn rồi được
        # giao lại — tức là tải lại cả file vì một lỗi có thể là vĩnh viễn.
        database.mark_source_item_quarantined(
            source_id, item_index, f"large_file_failed:{type(error).__name__}"[:500]
        )
        logger.exception(
            "large file worker: lỗi không lường trước",
            extra={"source_id": str(source_id), "item_index": item_index},
        )
        return

    database.record_large_file_progress(source_id, item_index, written)
    logger.info(
        "large file worker: đã land %s byte, bắt đầu bung",
        written,
        extra={"source_id": str(source_id), "item_index": item_index, "key": key},
    )

    if item["kind"] == "http" and _is_supported_archive(key):
        from storage_api.archive_review_store import queue_review
        queue_review(database, source_id, item_index, key, _filename_for(locator))
        database.mark_source_item_landed(source_id, item_index)
        return

    # "Đã lên S3" CHƯA phải "đã có ảnh trong registry" — cùng phân biệt mà
    # report_source_outcomes() giữ cho luồng NiFi. Chỉ khi bung ra được ít
    # nhất một ảnh hợp lệ thì item mới là 'landed'.
    if not _is_supported_archive(key):
        # File lớn KHÔNG phải archive (vd một .parquet 20 GB): đã nằm trong
        # landing nhưng đường bung này không xử lý được. Báo đúng chuyện đó
        # thay vì im lặng coi là xong.
        database.mark_source_item_quarantined(
            source_id, item_index, f"landed_but_not_a_streamable_archive:{key}"[:500]
        )
        return

    # Đổi pha hiển thị TRƯỚC khi bung: từ đây UI nói "Đang bung" thay vì
    # "Đang tải", và con số tiến độ chuyển sang đếm ảnh.
    database.mark_unpack_started(source_id, item_index)

    def on_unpack(committed: int, consumed: int) -> None:
        # Bung một archive 89 GB mất hàng giờ. Không có nhịp tim thì item bị
        # coi là chết giữa chừng và được giao lại — tức là tải lại từ đầu.
        #
        # Ghi SỐ ẢNH chứ không phải byte: ở pha này byte đã tải xong hết, nên
        # bytes_downloaded đứng im và không nói được gì về tiến triển.
        database.record_unpack_progress(source_id, item_index, committed)

    try:
        committed, quarantined = unpack_archive_to_dataset(
            s3,
            database,
            item["dataset_id"],
            str(item["source_system"]),
            key,
            settings.ingest_workers,
            settings.max_image_bytes,
            on_progress=on_unpack,
        )
    except ArchiveStreamError as error:
        # Archive đọc dở giữa dòng. Trả về hàng đợi: lượt sau
        # unpack_archive_to_dataset() bỏ qua mọi lô đã commit và chỉ làm phần
        # còn thiếu, nên thử lại rẻ chứ không phải làm lại từ đầu. Archive
        # hỏng THẬT thì lỗi lặp lại và trần claim_count sẽ chốt nó.
        database.release_source_item_claim(source_id, item_index)
        logger.warning(
            "large file worker: bung đứt giữa chừng, sẽ nối lại ở lượt sau: %s",
            error,
            extra={"source_id": str(source_id), "item_index": item_index, "key": key},
        )
        return
    except AnnotationValidationError as error:
        # "Không rút được ảnh nào" là kết luận CHUNG CUỘC về nội dung archive,
        # không phải sự cố đường truyền — thử lại sẽ ra đúng kết quả đó.
        database.mark_source_item_quarantined(source_id, item_index, str(error)[:500])
        logger.warning(
            "large file worker: archive không có ảnh dùng được",
            extra={"source_id": str(source_id), "item_index": item_index, "key": key},
        )
        return
    except Exception as error:  # noqa: BLE001
        database.mark_source_item_quarantined(
            source_id, item_index, f"unpack_failed:{type(error).__name__}"[:500]
        )
        logger.exception(
            "large file worker: lỗi không lường trước lúc bung",
            extra={"source_id": str(source_id), "item_index": item_index, "key": key},
        )
        return

    # NHÃN: chạy SAU khi ảnh xong, không gộp vào lượt bung.
    #
    # Thứ tự trong tar buộc phải vậy: nhãn nằm TRƯỚC ảnh (MonkeyDoc v2 mở đầu
    # bằng 2,6 GiB .json), nhưng muốn cắt tiền tố đường dẫn trong nhãn thì
    # phải biết ảnh land theo đường dẫn nào — lúc đọc nhãn thì chưa có ảnh.
    #
    # Lỗi ở bước này KHÔNG được làm hỏng phần ảnh đã commit: ảnh vẫn dùng
    # được, chỉ là thiếu ground truth. Báo cảnh báo rồi đi tiếp.
    try:
        labels = extract_labels_from_archive(
            s3,
            database,
            item["dataset_id"],
            str(item["source_system"]),
            key,
            settings.max_annotation_bytes,
            str(item["created_by"]),
        )
    except Exception:  # noqa: BLE001 — nhãn hỏng không được giết cả lượt ảnh
        logger.exception(
            "large file worker: rút nhãn thất bại, ảnh vẫn giữ",
            extra={"source_id": str(source_id), "item_index": item_index, "key": key},
        )
        labels = []

    updated = database.mark_source_item_landed(source_id, item_index)
    maybe_trigger_huggingface_label_source(database, updated)
    logger.info(
        "large file worker: bung xong %s ảnh (%s bị loại), %s file nhãn",
        committed,
        quarantined,
        len(labels),
        extra={"source_id": str(source_id), "item_index": item_index, "key": key},
    )


def _claim_moment(item: dict) -> datetime:
    """Ngày dùng trong landing key — lấy từ lúc item được TẠO, không phải
    now().

    landing_key() nhúng `dt=<ngày>` vào đường dẫn, nên dùng now() thì một item
    được giao lại qua nửa đêm sẽ land vào key khác và mất hết phần đã bung.
    Cùng cái bẫy mà _archive_moment() trong archive_stream.py đã chữa, chỉ khác
    tầng. created_at là mốc duy nhất ổn định qua mọi lượt thử lại.
    """
    created = item.get("created_at")
    if isinstance(created, datetime):
        return created if created.tzinfo else created.replace(tzinfo=UTC)
    return datetime.now(UTC)


def _is_supported_archive(key: str) -> bool:
    return key.lower().endswith(
        (".zip", ".tar.zst", ".tzst", ".tar.gz", ".tgz", ".tar")
    )


def _filename_for(locator: str) -> str:
    # Dùng lại đúng bộ suy tên file của claim response — đuôi có thể nằm trong
    # query string (CDN kiểu ModelScope), và landing_key() cần đuôi đó để đặt
    # extension cho object.
    from storage_api.sources import derive_filename

    return derive_filename(locator)
