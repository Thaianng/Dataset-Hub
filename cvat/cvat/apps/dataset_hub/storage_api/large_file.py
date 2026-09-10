"""Đường ingest cho file RẤT LỚN: tải song song theo dải byte, đẩy thẳng vào S3.

Vì sao tồn tại song song với luồng NiFi, thay vì thay thế nó:

  nhiều file NHỎ   -> NiFi   (retry, backpressure, provenance có sẵn)
  ít file RẤT LỚN  -> ở đây

Mô hình FlowFile của NiFi là "một processor nhận TRỌN một FlowFile rồi mới bàn
giao". Với một file 89 GB điều đó có nghĩa là 89 GB phải nằm trên đĩa của
container NiFi trước khi byte đầu tiên kịp lên S3, rồi bung archive lại cộng
thêm phần giải nén lên trên. Không có chỗ nào trong NiFi để streaming xuyên
bước — muốn vậy phải tự viết processor (NAR) riêng.

Điều này NGƯỢC với nguyên tắc trong README ("bắt byte đi qua API thì API thành
nút thắt"), và ngược có chủ đích: nguyên tắc đó viết cho 100k ảnh nhỏ, nơi
mỗi request là một lần API phải xếp hàng. Một file 89 GB là MỘT luồng chạy nền
duy nhất — nó không cạnh tranh request với ai, mà lại là chỗ duy nhất
streaming được.

Hai điều đo được trên nguồn thật (CDN ModelScope) định hình thiết kế này:

  1. CDN cho burst vài GB rồi BÓP mỗi kết nối xuống ~2 MB/s. Đo: cùng file,
     cùng máy, 1 luồng cho 77 MB/s ở phút đầu rồi tụt còn 2,3 MB/s.
  2. Giới hạn đó là PER-CONNECTION, không phải per-IP: 4 dải byte song song
     cho 10,1 MB/s tổng — gấp 4,4 lần. Và CDN trả HTTP 206 ở byte thứ 50 tỉ,
     tức là Range hoạt động thật trên toàn file.

Nên tải song song không phải tối ưu hoá sớm ở đây; nó là khác biệt giữa 8 giờ
và ~2 giờ cho một file.
"""

from __future__ import annotations

import logging
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from storage_api.s3 import S3Connector

logger = logging.getLogger(__name__)

# S3 đòi mọi phần trừ phần CUỐI phải >= 5 MiB. Đây là ràng buộc của giao thức,
# không phải lựa chọn.
MIN_PART_BYTES = 5 * 1024 * 1024

# Trần số phần của một multipart upload theo chuẩn S3.
MAX_PARTS = 10_000

# Bộ nhớ đỉnh = số luồng × kích thước phần. 4 × 64 MiB = 256 MiB, vừa với một
# container API bình thường và đủ lớn để không sinh quá nhiều phần: 89 GB /
# 64 MiB ~ 1400 phần, còn xa trần 10.000.
DEFAULT_PART_BYTES = 64 * 1024 * 1024

# 4 chứ không phải 16: đo thật cho thấy 4 luồng đã lấy gần hết phần lợi
# (2,3 -> 10,1 MB/s), và nguồn ngoài là hệ của người khác — mở thêm kết nối
# là đẩy tải sang phía họ để đổi lấy phần lợi ngày càng nhỏ, đúng lý lẽ đã
# dùng cho NETWORK_BOUND_CONCURRENCY của NiFi.
DEFAULT_WORKERS = 4

# UA rỗng bị một số CDN chặn thẳng ("denied by UA ACL = blacklist", đã xác
# nhận với ModelScope OSS) — cùng lý do NiFi phải đặt UA thật.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

RANGE_PROBE_TIMEOUT_SECONDS = 30

# Hạn cho MỘT thao tác socket. Nhỏ hơn nhiều so với hạn của cả phần: đây là
# "bao lâu không có byte nào thì coi là đứt", không phải "phần này được chạy
# bao lâu".
SOCKET_TIMEOUT_SECONDS = 120

# Hạn cho cả một phần. 64 MiB ở 1 MB/s là ~64 giây, nên 900 giây cho phép
# chậm gấp 14 lần mức đó rồi mới bỏ. Rộng tay có chủ đích: cắt sớm một phần
# đang bò chậm chỉ tổ phải tải lại từ đầu.
PART_READ_TIMEOUT_SECONDS = 900

# Đọc theo khối thay vì một read() lớn — điều kiện để kiểm tra được hạn chót
# giữa chừng.
READ_BLOCK_BYTES = 1024 * 1024

# Số lần thử lại MỘT phần trước khi bỏ cả lượt. Thử lại ở mức phần rẻ hơn
# nhiều bậc so với ở mức file: hỏng một phần 64 MiB mà phải tải lại 68 GB là
# vô lý.
PART_ATTEMPTS = 4


class LargeFileError(RuntimeError):
    """Nguồn hoặc S3 từ chối; item được quarantine với chính thông điệp này."""


class TransientLargeFileError(LargeFileError):
    """Lỗi có cơ hội tự hết ở lượt sau: 5xx, timeout, đứt kết nối.

    Tách khỏi lỗi vĩnh viễn vì hai bên xứng đáng hai kết cục khác nhau. Một
    auth_key hết hạn (403) mà thử lại 5 lần chỉ tốn thời gian; một CDN trả 502
    giữa chừng — đã gặp thật với ModelScope — mà quarantine vĩnh viễn thì mất
    trắng cả lượt tải chỉ vì một cơn nấc của bên kia.

    Ranh giới theo mã HTTP: 5xx và lỗi tầng mạng là tạm, 4xx là vĩnh viễn.
    408/429 xếp vào tạm vì chính chúng có nghĩa là "thử lại sau".
    """


# 408 Request Timeout và 429 Too Many Requests là 4xx nhưng ngữ nghĩa là
# "thử lại sau", nên xếp cùng nhóm tạm thời với 5xx.
_TRANSIENT_STATUSES = frozenset({408, 429})


def _http_error(message: str, status: int) -> LargeFileError:
    if status >= 500 or status in _TRANSIENT_STATUSES:
        return TransientLargeFileError(f"{message} (transient)")
    return LargeFileError(message)


@dataclass(frozen=True)
class RemoteFile:
    size_bytes: int
    supports_ranges: bool


def probe_remote_file(url: str) -> RemoteFile:
    """Kích thước và khả năng Range của một URL, bằng một request rẻ.

    Dùng GET với `Range: bytes=0-0` chứ không phải HEAD: nhiều CDN trả HEAD
    thiếu `Content-Length`/`Accept-Ranges` hoặc từ chối hẳn HEAD, trong khi
    một GET 1 byte luôn cho câu trả lời thật — 206 kèm `Content-Range` nói
    đủ cả hai điều cần biết.
    """
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
    )
    try:
        with urllib.request.urlopen(  # noqa: S310
            request, timeout=RANGE_PROBE_TIMEOUT_SECONDS
        ) as response:
            status = response.status
            content_range = response.headers.get("Content-Range")
            content_length = response.headers.get("Content-Length")
            response.read(1)
    except urllib.error.HTTPError as error:
        raise _http_error(f"source rejected range probe: status={error.code}", error.code) from error
    except urllib.error.URLError as error:
        # Lỗi tầng mạng (đứt kết nối, DNS, timeout) luôn là tạm thời.
        raise TransientLargeFileError(f"could not reach source: {error.reason}") from error

    # 206 + "bytes 0-0/12345" là câu trả lời chuẩn cho một Range hợp lệ.
    if status == 206 and content_range and "/" in content_range:
        total = content_range.rsplit("/", 1)[-1]
        if total.isdigit():
            return RemoteFile(size_bytes=int(total), supports_ranges=True)
    # 200 nghĩa là server BỎ QUA Range và định gửi cả file — không song song
    # được, và quan trọng hơn: cứ chia dải mà gửi thì mỗi "phần" sẽ là toàn
    # bộ file, ghép lại thành rác.
    size = int(content_length) if content_length and content_length.isdigit() else 0
    return RemoteFile(size_bytes=size, supports_ranges=False)


def _fetch_range(url: str, start: int, end: int) -> bytes:
    """Đọc [start, end] (bao gồm cả hai đầu, đúng ngữ nghĩa HTTP Range).

    Đọc theo KHỐI NHỎ với hạn chót tự tính, chứ không phải một response.read()
    duy nhất. Lý do là một bug đã gặp thật, không phải phòng xa:

    timeout của urllib là hạn cho MỘT THAO TÁC socket, không phải hạn cho cả
    lượt đọc. Một CDN nhỏ giọt vài byte mỗi lúc sẽ reset hạn đó mãi mãi, và
    một socket bị đóng nửa chừng (CLOSE_WAIT) thì read() trả về mà không báo
    lỗi. Cả hai đều khiến response.read() treo VÔ HẠN mà không ném gì.

    Đo được trên cụm này khi kéo 68 GB từ CDN ModelScope: tải đứng yên ở
    6016 MB suốt 15 phút, 4 socket ở CLOSE_WAIT, 0 byte qua eth0, không một
    dòng log lỗi. timeout=600 không cứu được vì chưa từng có thao tác socket
    nào chạm hạn 600 giây.

    Nên cần HAI hạn khác nhau:
      - hạn cho một lần đọc (timeout của socket) — bắt đứt hẳn
      - hạn cho CẢ phần (deadline tổng) — bắt nhỏ giọt và treo
    """
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Range": f"bytes={start}-{end}"}
    )
    expected = end - start + 1
    deadline = time.monotonic() + PART_READ_TIMEOUT_SECONDS
    try:
        with urllib.request.urlopen(  # noqa: S310
            request, timeout=SOCKET_TIMEOUT_SECONDS
        ) as response:
            if response.status != 206:
                # Server bỏ qua Range và trả cả file: ghép các "phần" như vậy
                # sẽ ra một object hỏng lớn gấp N lần. Hỏng to hơn im lặng.
                raise LargeFileError(
                    f"source ignored Range and returned status={response.status}; "
                    "cannot download in parallel"
                )
            chunks: list[bytes] = []
            received = 0
            while received < expected:
                block = response.read(min(READ_BLOCK_BYTES, expected - received))
                now = time.monotonic()
                if not block:
                    # EOF sớm: socket đóng nửa chừng. read() KHÔNG ném lỗi ở
                    # đây, nên nếu không tự bắt thì vòng lặp quay vô hạn.
                    raise TransientLargeFileError(
                        f"source closed early: bytes={start}-{end}, "
                        f"got={received}/{expected}"
                    )
                chunks.append(block)
                received += len(block)
                if now > deadline:
                    # Hạn cho cả phần. Đây là cái bắt được kiểu "nhỏ giọt":
                    # mỗi lần read() đều trả về byte nên timeout socket không
                    # bao giờ chạm, nhưng tốc độ thấp tới mức vô dụng.
                    raise TransientLargeFileError(
                        f"part exceeded time budget: bytes={start}-{end}, "
                        f"got={received}/{expected}"
                    )
            return b"".join(chunks)
    except urllib.error.HTTPError as error:
        raise _http_error(
            f"range download failed: bytes={start}-{end}, status={error.code}", error.code
        ) from error
    except (TimeoutError, OSError, urllib.error.URLError) as error:
        # OSError phủ cả ConnectionResetError và socket.timeout — nhóm lỗi mà
        # một CDN chập chờn ném ra giữa dòng.
        raise TransientLargeFileError(
            f"range download failed: bytes={start}-{end}, {error}"
        ) from error


def choose_part_size(size_bytes: int, preferred: int = DEFAULT_PART_BYTES) -> int:
    """Kích thước phần vừa tôn trọng sàn 5 MiB của S3, vừa không vượt trần
    10.000 phần. Với file rất lớn, trần số phần mới là ràng buộc quyết định:
    64 MiB × 10.000 = 640 GB, nên file lớn hơn thế tự động dùng phần to hơn."""
    part = max(preferred, MIN_PART_BYTES)
    if size_bytes <= 0:
        return part
    required = -(-size_bytes // MAX_PARTS)  # chia lên
    return max(part, required)


def download_to_s3(
    s3: S3Connector,
    url: str,
    bucket: str,
    key: str,
    *,
    size_bytes: int | None = None,
    workers: int = DEFAULT_WORKERS,
    part_bytes: int = DEFAULT_PART_BYTES,
    content_type: str = "application/octet-stream",
    on_progress=None,
) -> int:
    """Tải `url` vào `s3://bucket/key` bằng nhiều dải byte song song.

    Trả về số byte đã ghi. KHÔNG chạm đĩa: mỗi dải tải xong được đẩy ngay
    thành một phần của multipart upload rồi giải phóng, nên bộ nhớ đỉnh là
    `workers × part_bytes`, độc lập với kích thước file.

    `on_progress(bytes_done, bytes_total)` được gọi sau MỖI phần hoàn tất —
    tầng trên dùng để ghi tiến độ vào sổ, và đó cũng là thứ giữ cho item khỏi
    bị coi là "đã chết" trong lúc còn đang chạy.

    Nguồn không hỗ trợ Range rơi về một luồng tuần tự, vẫn streaming vào S3
    (vẫn được lợi phần không-chạm-đĩa, chỉ mất phần song song).
    """
    # ĐÃ CÓ ĐỦ TRÊN S3 thì không tải lại. Kiểm tra này phải đứng TRƯỚC cả
    # probe_remote_file(): nguồn ngoài có thể đã hết hạn link hoặc chết, mà
    # byte thì đã nằm sẵn trong landing từ lượt trước.
    #
    # Không có nhánh này, mọi lần gọi lại cho một item đã land xong sẽ tải lại
    # từ đầu. Đã gặp thật: sau khi dọn dữ liệu để bung lại, worker kéo lại
    # trọn 68 GB ở 21 MB/s trong khi object đích đã hoàn chỉnh — thuần lãng
    # phí, và còn đẩy thêm tải lên CDN của bên thứ ba.
    #
    # So khớp KÍCH THƯỚC chứ không chỉ sự tồn tại: một object dở dang từ lượt
    # hỏng trước phải được tải lại, không được coi là xong.
    if size_bytes:
        try:
            existing = s3.object_size(bucket, key)
        except Exception:  # noqa: BLE001 — chưa có object là chuyện bình thường
            existing = None
        if existing == size_bytes:
            logger.info(
                "object đã có đủ trên S3, bỏ qua bước tải",
                extra={"key": key, "size": existing},
            )
            if on_progress is not None:
                on_progress(size_bytes, size_bytes)
            return size_bytes

    remote = probe_remote_file(url)
    total = size_bytes or remote.size_bytes
    if total <= 0:
        raise LargeFileError(
            "source did not report a size; cannot plan a multipart upload for "
            f"url={url[:120]!r}"
        )
    if not remote.supports_ranges:
        logger.warning(
            "source does not support HTTP Range; downloading with a single stream",
            extra={"url": url[:120]},
        )
        return _download_single_stream(
            s3, url, bucket, key, total, content_type, on_progress
        )

    part = choose_part_size(total, part_bytes)
    boundaries = [
        (index + 1, offset, min(offset + part, total) - 1)
        for index, offset in enumerate(range(0, total, part))
    ]
    # NỐI LẠI: các phần đã upload vẫn nằm nguyên phía S3 sau khi process chết.
    # Hỏi S3 xem còn thiếu phần nào thay vì tải lại từ đầu — hỏng ở 90% của
    # 68 GB mà làm lại cả 61 GB đã xong là ~2 giờ vứt đi. Đối xứng với việc
    # nối lại lượt bung trong archive_stream.py; thiếu vế này thì vế kia gần
    # như vô nghĩa, vì tải mới là nửa chậm.
    #
    # An toàn vì part_size chỉ phụ thuộc `total`, mà `total` do chính nguồn
    # khai: cùng file thì ranh giới các phần y hệt lượt trước, nên phần số N
    # của lượt này đúng là dải byte của phần số N lượt trước.
    upload_id = s3.find_multipart(bucket, key)
    done: dict[int, str] = {}
    if upload_id is not None:
        done = s3.completed_parts(bucket, key, upload_id)
        if done:
            logger.info(
                "nối lại lượt tải: %s/%s phần đã xong từ lượt trước",
                len(done), len(boundaries),
                extra={"key": key},
            )
    else:
        upload_id = s3.create_multipart(bucket, key, content_type)

    etags: list[tuple[int, str]] = [(number, tag) for number, tag in done.items()]
    remaining = [b for b in boundaries if b[0] not in done]
    done_bytes = total - sum(end - start + 1 for _, start, end in remaining)
    try:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="largefile") as pool:
            futures = {
                pool.submit(_transfer_part, s3, url, bucket, key, upload_id, number, start, end):
                    (number, end - start + 1)
                for number, start, end in remaining
            }
            for future in as_completed(futures):
                number, length = futures[future]
                etags.append((number, future.result()))
                done_bytes += length
                if on_progress is not None:
                    on_progress(done_bytes, total)
    except BaseException:
        # KHÔNG abort nữa: các phần đã xong chính là thứ lượt sau nối vào.
        # Abort ở đây sẽ xoá đúng phần việc mà cơ chế nối lại vừa dựng ra.
        #
        # Rác thì vẫn phải có đường dọn, chỉ là không dọn ở đây: lifecycle
        # rule dataset-hub-abort-incomplete-multipart huỷ mọi lượt dở dang quá
        # 7 ngày (infra/viettel/apply_lifecycle.py). Đổi "dọn ngay nhưng mất
        # việc" lấy "giữ việc, dọn sau 7 ngày" — với 68 GB thì đó là đổi
        # đúng chiều.
        logger.warning(
            "lượt tải hỏng; giữ lại %s phần đã xong để nối lại",
            len(etags), extra={"key": key, "upload_id": upload_id},
        )
        raise
    s3.complete_multipart(bucket, key, upload_id, etags)
    return total


def _transfer_part(
    s3: S3Connector, url: str, bucket: str, key: str, upload_id: str,
    number: int, start: int, end: int,
) -> str:
    """Tải một dải byte rồi đẩy thành một phần multipart, có thử lại.

    Thử lại Ở ĐÂY chứ không phải ở tầng trên, vì phạm vi hỏng khác hẳn nhau:
    một phần 64 MiB hỏng mà phải bỏ cả lượt 68 GB là đổi 0,1% lấy 100%. CDN
    này đã chứng minh nó ngắt kết nối giữa chừng, nên đây là đường thường
    gặp chứ không phải đường hiếm.

    Chỉ thử lại lỗi TẠM: 403 vì auth_key hết hạn thì thử lại 4 lần cũng vậy.
    """
    last: TransientLargeFileError | None = None
    for attempt in range(1, PART_ATTEMPTS + 1):
        try:
            return s3.upload_part(
                bucket, key, upload_id, number, _fetch_range(url, start, end)
            )
        except TransientLargeFileError as error:
            last = error
            if attempt < PART_ATTEMPTS:
                delay = min(2 ** (attempt - 1), 30)
                logger.warning(
                    "phần tải hỏng tạm thời, thử lại sau %ss: %s", delay, error,
                    extra={"part": number, "attempt": attempt},
                )
                time.sleep(delay)
    assert last is not None
    raise last


def _download_single_stream(
    s3: S3Connector, url: str, bucket: str, key: str, total: int,
    content_type: str, on_progress,
) -> int:
    """Nguồn không cho Range: đọc tuần tự nhưng vẫn đẩy từng phần lên S3 ngay,
    nên vẫn không cần chỗ trên đĩa."""
    part = choose_part_size(total)
    upload_id = s3.create_multipart(bucket, key, content_type)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    etags: list[tuple[int, str]] = []
    done = 0
    try:
        with urllib.request.urlopen(  # noqa: S310
            request, timeout=PART_READ_TIMEOUT_SECONDS
        ) as response:
            number = 1
            while True:
                chunk = response.read(part)
                if not chunk:
                    break
                etags.append((number, s3.upload_part(bucket, key, upload_id, number, chunk)))
                done += len(chunk)
                if on_progress is not None:
                    on_progress(done, total)
                number += 1
    except BaseException:
        s3.abort_multipart(bucket, key, upload_id)
        raise
    if not etags:
        s3.abort_multipart(bucket, key, upload_id)
        raise LargeFileError(f"source returned an empty body: url={url[:120]!r}")
    s3.complete_multipart(bucket, key, upload_id, etags)
    return done
