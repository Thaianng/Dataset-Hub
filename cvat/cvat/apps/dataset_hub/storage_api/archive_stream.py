"""Bung archive ĐÃ LAND thành ảnh, đọc tuần tự từ S3, không giải nén ra đĩa.

Nửa còn lại của đường ingest file lớn. large_file_worker đưa được 89 GB lên
landing mà không chạm đĩa, nhưng một `.tar.zst` nằm trong landing vẫn chưa
phải ảnh trong registry — file này làm nốt phần đó.

Vì sao không dùng lại nhánh bung của NiFi: nhánh đó gọi UnpackContent, và
UnpackContent vật chất hoá TOÀN BỘ entry thành FlowFile trước khi bước sau
chạy. Với một archive nén 89 GB thì phần giải nén còn lớn hơn nữa, và nó phải
nằm đủ trên đĩa container cùng lúc.

Cách ở đây: một dòng byte duy nhất chảy qua ba tầng, không tầng nào giữ lại
quá một buffer nhỏ.

    S3 ranged GET ──> giải nén zstd ──> đọc tar tuần tự ──> land + commit
    (8 MiB/lần)       (streaming)       (từng entry)        (theo lô)

Bộ nhớ đỉnh là (buffer đọc + entry LỚN NHẤT trong archive), không phải kích
thước archive. Một ảnh scan tài liệu vài MB thì đỉnh nằm ở mức vài chục MB dù
archive 89 GB.

Ràng buộc quan trọng: tar là định dạng TUẦN TỰ, không có mục lục ở đầu. Nên
không thể nhảy tới entry thứ N, và không thể xử lý song song nhiều entry từ
nhiều vị trí. Song song chỉ nằm ở tầng land+commit (đã đọc byte ra rồi), đúng
chỗ mà parquet_split.py cũng đặt nó.
"""

from __future__ import annotations

import hashlib
import io
import logging
import tarfile
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import zstandard as zstd

from storage_api.archive import (
    MAX_COMPRESSION_RATIO,
    MAX_ENTRIES,
    MAX_TOTAL_UNCOMPRESSED_BYTES,
    safe_entry_name,
)
from storage_api.database import DatabaseConnector
from storage_api.errors import AnnotationValidationError
from storage_api.ingest import run_batch
from storage_api.models import CommitItem, IngestCommitRequest
from storage_api.parquet_split import _S3RangeFile
from storage_api.s3 import S3Connector, landing_key
from storage_api.audio_probe import AUDIO_SUFFIXES
from storage_api.sources import IMAGE_SUFFIXES, detect_split_from_path

logger = logging.getLogger(__name__)

# Kích thước một lượt ranged GET từ S3. Đủ lớn để không biến việc đọc thành
# hàng nghìn request nhỏ, đủ nhỏ để không thành một khối RAM đáng kể.
READ_CHUNK_BYTES = 8 * 1024 * 1024

# Số ảnh gộp vào một lần run_batch(). Cùng bậc với MergeContent của NiFi (128)
# — đủ để chi phí mỗi batch bị chia nhỏ, đủ ngắn để một lỗi không kéo theo
# quá nhiều ảnh phải làm lại.
BATCH_SIZE = 128

# Trần cho MỘT entry. Một tar hỏng có thể khai size khổng lồ ở header và khiến
# một lần đọc nuốt hết RAM — đây là dữ liệu từ nguồn ngoài, không tin được.
MAX_ENTRY_BYTES = 512 * 1024 * 1024


class ArchiveStreamError(RuntimeError):
    """Archive không đọc được; item được quarantine với chính thông điệp này."""


class _S3SequentialReader(io.RawIOBase):
    """Đọc TUẦN TỰ một object S3 bằng ranged GET nối tiếp nhau.

    Khác _S3RangeFile trong parquet_split.py (seek được, vì pyarrow nhảy tới
    footer rồi nhảy tới từng row-group): ở đây không cần seek, và không được
    phép seek — tar chỉ đọc xuôi. Giữ interface tối thiểu để không ai vô tình
    dùng nó theo kiểu truy cập ngẫu nhiên.
    """

    def __init__(self, s3: S3Connector, bucket: str, key: str, size: int) -> None:
        self._s3 = s3
        self._bucket = bucket
        self._key = key
        self._size = size
        self._offset = 0
        self._buffer = b""

    def readable(self) -> bool:
        return True

    def readinto(self, target) -> int:  # noqa: ANN001
        if not self._buffer:
            if self._offset >= self._size:
                return 0
            length = min(READ_CHUNK_BYTES, self._size - self._offset)
            self._buffer = self._s3.read_range(self._bucket, self._key, self._offset, length)
            if not self._buffer:
                return 0
            self._offset += len(self._buffer)
        count = min(len(target), len(self._buffer))
        target[:count] = self._buffer[:count]
        self._buffer = self._buffer[count:]
        return count

    @property
    def bytes_consumed(self) -> int:
        return self._offset


def _open_tar_stream(reader: io.RawIOBase, key: str) -> tarfile.TarFile:
    """`mode='r|'` chứ không phải `'r'`: dạng có `|` là chế độ STREAM, không
    bao giờ seek. Dạng không `|` sẽ cố nhảy tới cuối file để đọc mục lục và
    thất bại ngay trên một dòng không seek được."""
    if key.lower().endswith((".tar.zst", ".tzst")):
        stream = zstd.ZstdDecompressor().stream_reader(io.BufferedReader(reader))
    elif key.lower().endswith((".tar.gz", ".tgz", ".tar")):
        # tarfile tự lo gzip khi để nó tự dò ('r|*').
        return tarfile.open(fileobj=io.BufferedReader(reader), mode="r|*")
    else:
        raise ArchiveStreamError(f"unsupported archive type for streaming unpack: key={key!r}")
    try:
        return tarfile.open(fileobj=stream, mode="r|")
    except tarfile.TarError as error:
        raise ArchiveStreamError(f"could not open tar stream: {error}") from error


def _iter_image_entries(
    tar: tarfile.TarFile, suffixes: tuple[str, ...] = IMAGE_SUFFIXES
) -> Iterator[tuple[str, bytes]]:
    """Yield (đường dẫn trong archive, byte) cho từng entry LÀ ẢNH.

    Lọc theo đuôi ở đây — khác nguyên tắc "để server quyết bằng probe" của
    list_s3_source(): ở đó bỏ sót một file chỉ tốn một lần probe, còn ở đây
    mỗi entry không phải ảnh mà vẫn đọc ra RAM là tốn đúng kích thước nó.
    Một archive tài liệu chứa cả .json/.txt/.pdf lẫn ảnh, và probe_image()
    vẫn là bên quyết định cuối cùng cho những gì lọt qua.
    """
    while True:
        try:
            member = tar.next()
        except tarfile.TarError as error:
            raise ArchiveStreamError(f"archive is corrupt mid-stream: {error}") from error
        if member is None:
            return
        # GIẢI PHÓNG TarInfo đã duyệt. tarfile giữ MỌI entry đã đọc
        # trong tar.members — kể cả chế độ stream, kể cả entry đã bỏ qua.
        # Với archive 1 triệu entry đó là ~1 GB rò rỉ, tăng đều suốt lượt
        # chạy (đo thật: +152 MB mỗi 3 phút).
        #
        # Chỉ an toàn vì cả hai vòng lặp ở đây đọc TUẦN TỰ MỘT LƯỢT và
        # không bao giờ tra lại entry cũ — getmember()/extractfile(tên)
        # sẽ hỏng nếu dùng sau khi xoá.
        tar.members.clear()
        if not member.isfile():
            continue
        if not member.name.lower().endswith(suffixes):
            continue
        if member.size > MAX_ENTRY_BYTES:
            logger.warning(
                "skipping oversized archive entry",
                # KHÔNG dùng khoá "name": LogRecord đã có trường đó (tên
                # logger), và logging ném KeyError lúc chạy nếu extra đụng nó.
                extra={"entry_name": member.name, "entry_size": member.size},
            )
            continue
        handle = tar.extractfile(member)
        if handle is None:
            continue
        yield member.name, handle.read()


def _iter_zip_image_entries(
    s3: S3Connector, archive_key: str, archive_size: int, suffixes: tuple[str, ...] = IMAGE_SUFFIXES
) -> Iterator[tuple[str, bytes]]:
    handle = _S3RangeFile(s3, s3.bucket, archive_key, archive_size)
    try:
        archive = zipfile.ZipFile(handle)
    except zipfile.BadZipFile as error:
        raise ArchiveStreamError(f"invalid zip archive: key={archive_key!r}, error={error}") from error
    with archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if len(infos) > MAX_ENTRIES:
            raise ArchiveStreamError(
                f"zip has too many entries: entries={len(infos)}, limit={MAX_ENTRIES}"
            )
        declared_total = sum(info.file_size for info in infos)
        if declared_total > MAX_TOTAL_UNCOMPRESSED_BYTES:
            raise ArchiveStreamError(
                "zip uncompressed size exceeds limit: "
                f"declared_bytes={declared_total}, limit={MAX_TOTAL_UNCOMPRESSED_BYTES}"
            )
        if archive_size > 0 and declared_total / archive_size > MAX_COMPRESSION_RATIO:
            raise ArchiveStreamError(
                "zip compression ratio is unsafe: "
                f"ratio={declared_total / archive_size:.0f}:1, limit={MAX_COMPRESSION_RATIO}:1"
            )
        for info in infos:
            name = safe_entry_name(info.filename)
            if name is None or not name.lower().endswith(suffixes):
                continue
            if info.file_size > MAX_ENTRY_BYTES:
                raise ArchiveStreamError(
                    f"zip image entry exceeds limit: entry={name!r}, size_bytes={info.file_size}, "
                    f"limit={MAX_ENTRY_BYTES}"
                )
            with archive.open(info) as entry:
                payload = entry.read(MAX_ENTRY_BYTES + 1)
            if len(payload) > MAX_ENTRY_BYTES:
                raise ArchiveStreamError(
                    f"zip image entry exceeds declared limit while reading: entry={name!r}"
                )
            yield name, payload


def _entry_token(archive_key: str, path: str) -> str:
    """Token của landing key, TẤT ĐỊNH theo (archive, đường dẫn trong archive).

    KHÔNG dùng uuid4(): landing_key nằm trong CommitItem, và
    run_batch()::_replay_if_successful() so danh sách item của một batch_id đã
    commit với danh sách gửi lên — khác nhau là ConflictError. Token ngẫu
    nhiên khiến bung lại cùng archive sinh key mới, nên lần chạy thứ hai nổ
    thay vì phát lại kết quả cũ.

    Đã gặp thật trong test đầu-cuối: lần bung thứ hai của đúng một archive báo
    "batch_id is already committed with different items".

    Băm chứ không ghép chuỗi: đường dẫn trong archive có thể dài, chứa ký tự
    bất kỳ và trùng tên sau khi cắt — băm cho ra token cố định, an toàn cho
    tên object.
    """
    digest = hashlib.sha256(f"{archive_key}\x00{path}".encode()).hexdigest()
    return digest[:32]


def _land_entry(
    s3: S3Connector,
    source_system: str,
    moment: datetime,
    archive_key: str,
    entry: tuple[str, bytes],
) -> CommitItem:
    """Đẩy byte của một entry vào landing rồi trả về mô tả để commit.

    Chạy song song qua ThreadPoolExecutor: PUT lên S3 là I/O mạng, và đây là
    bước duy nhất song song được — việc ĐỌC archive buộc phải tuần tự.
    """
    path, payload = entry
    # original_name = ĐƯỜNG DẪN ĐẦY ĐỦ trong archive, không phải mỗi tên file.
    #
    # run_batch() giữ bất biến "tối đa 1 alias ACTIVE cho mỗi
    # (dataset_id, original_name)", và TRÙNG TÊN LUÔN SUPERSEDE — bất kể nội
    # dung khác nhau (xem ingest.py::_plan_supersedes). Cắt còn tên file thì
    # hai ảnh KHÁC NHAU ở hai thư mục con cùng tên sẽ nuốt nhau, im lặng,
    # không một lỗi nào.
    #
    # Archive nào cũng có nguy cơ đó vì thư mục con đánh số là cách chia
    # thường gặp khi có hàng triệu file (ở đây: 34 thư mục 000..033). Bộ dữ
    # liệu đang kéo tình cờ đánh số tên file TOÀN CỤC nên 33.351 đường dẫn cho
    # 33.351 tên duy nhất — nhưng đó là may, không phải bảo đảm, và tuyến này
    # là năng lực chung chứ không phải một ca.
    #
    # Đường dẫn đầy đủ là định danh DUY NHẤT có sẵn: tar không cho hai entry
    # cùng đường dẫn trong một archive.
    name = path
    key = landing_key(
        s3.raw_root, source_system, path.rsplit("/", 1)[-1], moment,
        _entry_token(archive_key, path),
    )
    # media_type để mặc định octet-stream: probe_image() trong run_batch mới
    # là bên quyết định mime thật từ BYTE, không phải từ tên hay header.
    s3.put_landing(key, payload, "application/octet-stream")
    attributes: dict[str, Any] = {"source_type": "archive"}
    split = detect_split_from_path(path)
    if split is not None:
        attributes["split"] = split
    return CommitItem(
        landing_key=key, original_name=name, original_path=path, attrs=attributes
    )


def _archive_moment(archive_key: str) -> datetime:
    """Ngày dùng trong landing key, suy từ chính archive key.

    Landing key của archive đã mang `dt=<ngày land>`; dùng lại đúng ngày đó
    khiến ảnh bung ra nằm cùng phân vùng ngày với archive sinh ra chúng, và
    quan trọng hơn: bung lại vào hôm sau vẫn cho ra CÙNG key.
    """
    for segment in archive_key.split("/"):
        if segment.startswith("dt="):
            try:
                return datetime.fromisoformat(segment[3:]).replace(tzinfo=UTC)
            except ValueError:
                break
    return datetime.now(UTC)


def _batch_id_for(archive_key: str, batch_index: int) -> str:
    # batch_id gắn với KEY và số thứ tự lô: chạy lại cùng archive cho ra cùng
    # batch_id, nên run_batch() phát lại kết quả cũ thay vì nhân đôi ảnh. Đây
    # là thứ khiến việc bung lại sau khi đứt giữa chừng an toàn.
    return f"archive-{archive_key}-{batch_index}"[:200]


def _completed_batch(
    database: DatabaseConnector, archive_key: str, batch_index: int
) -> int | None:
    """Số ảnh của lô `batch_index` nếu nó ĐÃ commit thành công, None nếu chưa.

    Đây là cái cho phép nối lại lượt bung. Lô đã xong thì bỏ qua toàn bộ phần
    đắt của nó: 128 lần PUT lên landing, cộng probe + băm + CopyObject sang CAS
    cho từng ảnh trong run_batch(). Byte nén thì vẫn phải đọc lại — tar không
    có mục lục nên không nhảy tới giữa dòng được — nhưng đọc lại byte từ S3 nội
    bộ rẻ hơn nhiều bậc so với land + probe lại từng ảnh.
    """
    state = database.batch_state(_batch_id_for(archive_key, batch_index))
    if state is None or state.status != "success":
        return None
    # Đọc bộ đếm SẴN CÓ trên ingest_batches thay vì gọi batch_items() rồi
    # len() nó. Cách cũ tải về cả 128 dòng chỉ để đếm — vô hại ở quy mô nhỏ,
    # nhưng archive này có ~8.140 lô (1,04 triệu ảnh), nên một lượt nối lại ở
    # gần cuối sẽ kéo về hơn một triệu dòng chỉ để bỏ đi.
    #
    # n_scanned - n_corrupt khớp đúng cách flush() đếm `committed`: mọi item
    # không bị quarantine.
    return max(0, state.counters.n_scanned - state.counters.n_corrupt)


def unpack_archive_to_dataset(
    s3: S3Connector,
    database: DatabaseConnector,
    dataset_id: UUID,
    source_system: str,
    archive_key: str,
    workers: int,
    max_image_bytes: int,
    *,
    on_progress=None,
) -> tuple[int, int]:
    """Bung archive tại `archive_key` thành ảnh trong dataset.

    Trả về (số ảnh committed, số ảnh quarantined).

    `on_progress(n_committed, bytes_consumed)` gọi sau mỗi lô — tầng trên dùng
    để làm mới claimed_at, vì bung một archive 89 GB mất hàng giờ và không có
    nhịp tim thì item bị coi là chết giữa chừng.

    NỐI LẠI KHI ĐỨT: gọi lại đúng hàm này với cùng `archive_key` sẽ bỏ qua mọi
    lô đã commit xong và chỉ làm phần còn thiếu. Xem _completed_batch().
    """
    # Bộ audio lấy file ghi âm trong archive, bộ ảnh lấy ảnh: entry khác loại
    # bị bỏ qua ngay ở đây thay vì đọc ra RAM rồi mới bị ingest từ chối.
    suffixes = tuple(sorted(AUDIO_SUFFIXES)) if database.dataset_media_kind(dataset_id) == "audio" else IMAGE_SUFFIXES
    size = s3.object_size(s3.bucket, archive_key)
    reader: _S3SequentialReader | None = None
    tar: tarfile.TarFile | None = None
    if archive_key.lower().endswith(".zip"):
        entries = _iter_zip_image_entries(s3, archive_key, size, suffixes)
    else:
        reader = _S3SequentialReader(s3, s3.bucket, archive_key, size)
        tar = _open_tar_stream(reader, archive_key)
        entries = _iter_image_entries(tar, suffixes)
    # moment TẤT ĐỊNH theo archive, không phải now(): landing_key nhúng
    # dt=<ngày> vào đường dẫn, nên bung lại vào hôm sau sẽ sinh key khác
    # và lại rơi vào đúng ConflictError mà _entry_token() vừa chữa.
    moment = _archive_moment(archive_key)
    committed = quarantined = 0
    batch_index = 0
    resumed_batches = 0
    pending: list[tuple[str, bytes]] = []

    def flush() -> None:
        nonlocal committed, quarantined, batch_index, resumed_batches, pending
        if not pending:
            return
        already = _completed_batch(database, archive_key, batch_index)
        if already is not None:
            # Lô này đã commit ở lượt trước. Bỏ qua trước khi land bất cứ byte
            # nào — đây chính là chỗ tiết kiệm của việc nối lại. Không cộng vào
            # `quarantined`: số đó đã tính ở lượt trước, và cộng lại sẽ khiến
            # tổng cuối cùng sai.
            committed += already
            resumed_batches += 1
            batch_index += 1
            pending = []
            return
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="archive") as pool:
            items = list(
                pool.map(
                    lambda e: _land_entry(s3, source_system, moment, archive_key, e),
                    pending,
                )
            )
        report = run_batch(
            s3,
            database,
            IngestCommitRequest(
                batch_id=_batch_id_for(archive_key, batch_index),
                dataset_id=dataset_id,
                source_system=source_system,
                items=items,
            ),
            workers,
            max_image_bytes,
        )
        committed += sum(1 for r in report.items if r.status != "quarantined")
        quarantined += sum(1 for r in report.items if r.status == "quarantined")
        batch_index += 1
        pending = []
        if on_progress is not None:
            on_progress(committed, size if reader is None else reader.bytes_consumed)

    try:
        for entry in entries:
            pending.append(entry)
            if len(pending) >= BATCH_SIZE:
                flush()
        flush()
    except (ArchiveStreamError, ArchiveError):
        raise
    except zstd.ZstdError as error:
        raise ArchiveStreamError(f"zstd stream is corrupt: {error}") from error
    finally:
        if tar is not None:
            tar.close()

    if resumed_batches:
        logger.info(
            "bung nối lại: bỏ qua %s lô đã commit từ lượt trước",
            resumed_batches,
            extra={"archive_key": archive_key, "batches_total": batch_index},
        )
    if committed == 0:
        raise AnnotationValidationError(
            f"no images could be extracted from archive: key={archive_key!r}, "
            f"quarantined={quarantined}"
        )
    return committed, quarantined
