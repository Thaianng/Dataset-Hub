"""Adapter S3. Chỉ dùng API S3 chuẩn.

Một bucket duy nhất (`vtsai-datalake` trên Viettel Cloud), dùng chung với các hệ
thống khác trong tổ chức (backup Gitea, log Loki...) — không phải bucket riêng
của Dataset Hub. Ba vùng logic trước đây là ba bucket tách biệt giờ là ba
prefix dưới một namespace riêng để không đụng dữ liệu của hệ khác:

  {prefix}raw/landing/dt=…/src=…/<uuid>.<ext>   sống 30 ngày rồi bị lifecycle xoá
  {prefix}blobs/img/sha256/ab/cd/<hex>          CAS ảnh, bất biến, không ghi đè
  {prefix}blobs/ann/sha256/ab/cd/<hex>          CAS nhãn nguyên bản, cùng luật
  {prefix}curated/warehouse/<dataset>/<version>/ members.parquet + manifest.json

Đổi sang một bucket riêng của Dataset Hub sau này: đặt S3_KEY_PREFIX="" — code
không đổi, chỉ mất phần fan-out theo prefix mà cũng không cần nữa.
"""

import hashlib
import logging
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import boto3
from botocore.config import Config
from botocore.exceptions import (
    ClientError,
    ConnectionClosedError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)

from storage_api.bounded_cache import BoundedTtlCache
from storage_api.errors import ObjectIntegrityError, ObjectMissingError, ObjectTooLargeError

logger = logging.getLogger(__name__)

RETRYABLE_ERRORS = (
    ConnectTimeoutError,
    ConnectionClosedError,
    EndpointConnectionError,
    ReadTimeoutError,
)
ANNOTATION_PREVIEW_CACHE_BYTES = 32 * 1024 * 1024
ANNOTATION_PREVIEW_CACHE_TTL_SECONDS = 120.0


def client_error_details(error: ClientError) -> tuple[int | None, str, str]:
    response = error.response
    metadata = response.get("ResponseMetadata", {})
    error_body = response.get("Error", {})
    status = metadata.get("HTTPStatusCode") if isinstance(metadata, Mapping) else None
    code = error_body.get("Code") if isinstance(error_body, Mapping) else None
    message = error_body.get("Message") if isinstance(error_body, Mapping) else None
    return (
        status if isinstance(status, int) else None,
        code if isinstance(code, str) else "unknown",
        message if isinstance(message, str) else "unknown",
    )


def normalize_prefix(key_prefix: str) -> str:
    stripped = key_prefix.strip("/")
    return f"{stripped}/" if stripped else ""


def split_uri(uri: str, bucket: str) -> str:
    """s3://bucket/key -> key. Dataset Hub chỉ dùng một bucket duy nhất nên
    giả định bucket trong URI luôn khớp; lệch bucket nghĩa là dữ liệu từ một
    lần cấu hình khác, không nên âm thầm đọc nhầm."""
    prefix = f"s3://{bucket}/"
    if not uri.startswith(prefix):
        raise ValueError(f"unexpected curated URI, bucket mismatch: uri={uri!r}, bucket={bucket!r}")
    return uri[len(prefix) :]


# Segment CAS theo loại nội dung. Ảnh giữ nguyên `img` nên mọi object đã nằm
# trên bucket không phải di chuyển. Đây là bảng duy nhất định nghĩa ánh xạ này.
CAS_SEGMENTS = {"image": "img", "audio": "aud", "annotation": "ann"}


def cas_key(blobs_root: str, kind: str, content_hash_hex: str) -> str:
    """<segment>/sha256/ab/cd/<hex> — fan-out hai cấp, 65.536 thư mục.

    Chỉ dùng để SINH key lúc ghi lần đầu. Mọi lần đọc về sau phải lấy
    `blobs.s3_key` đã lưu chứ không tính lại từ hash: cùng một chuỗi byte về lý
    thuyết có thể được nhận là hai `kind` khác nhau, và khi đó DB mới là nguồn
    chân lý về việc nó thật sự nằm ở đâu.
    """
    segment = CAS_SEGMENTS.get(kind)
    if segment is None:
        raise ValueError(f"unknown blob kind: kind={kind!r}")
    return (
        f"{blobs_root}{segment}/sha256/{content_hash_hex[0:2]}/{content_hash_hex[2:4]}/"
        f"{content_hash_hex}"
    )


def safe_segment(value: str, limit: int = 64) -> str:
    cleaned = "".join(
        character if character.isalnum() or character in "-_." else "-"
        for character in value
    ).strip("-.")
    return (cleaned or "unknown")[:limit]


def landing_key(
    raw_root: str, source_system: str, original_name: str, moment: datetime, token: str
) -> str:
    """landing/dt=…/src=…/<uuid><ext> — phân vùng theo ngày và nguồn như tài liệu.

    Tên object không mang tên file gốc: tên gốc là dữ liệu, được giữ ở cột
    original_name chứ không phải trong đường dẫn.
    """
    # Path.suffix chỉ trả THÀNH PHẦN CUỐI: 'bundle.tar.zst' -> '.zst', mất
    # '.tar'. Với archive nén hai lớp điều đó không chỉ xấu tên mà làm HỎNG
    # chức năng: large_file_worker::_is_streamable_archive() và
    # archive_stream::_open_tar_stream() đều nhận dạng theo đuôi, nên một
    # '.tar.zst' land thành '.zst' sẽ bị quarantine là "không phải archive
    # bung được" dù vừa tải về đúng 68 GB. Đã gặp thật trong test đầu-cuối.
    #
    # Nên giữ CẢ hai thành phần khi thành phần áp chót là một lớp container
    # thật ('.tar'), không phải một phần của tên ('my.dataset.zst').
    suffixes = [part.lower() for part in Path(original_name).suffixes[-2:]]
    if len(suffixes) == 2 and suffixes[0] == ".tar":
        suffix = "".join(suffixes)
    else:
        suffix = suffixes[-1] if suffixes else ""
    parts = [part for part in suffix.split(".") if part]
    extension = suffix if len(suffix) <= 9 and all(p.isalnum() for p in parts) else ""
    return (
        f"{raw_root}landing/dt={moment.date().isoformat()}"
        f"/src={safe_segment(source_system)}/{token}{extension}"
    )


class S3Connector:
    def __init__(
        self,
        internal_endpoint: str | None,
        public_endpoint: str | None,
        access_key_id: str,
        secret_access_key: str,
        region: str,
        addressing_style: str,
        bucket: str,
        key_prefix: str,
        presigned_url_ttl_seconds: int,
        max_pool_connections: int,
    ) -> None:
        # SigV4 bắt buộc: một số proxy/gateway S3-compatible bỏ qua tham số
        # response-* ở đường SigV2 khi kiểm chữ ký (từng thấy ở SeaweedFS).
        config = Config(
            signature_version="s3v4",
            retries={"max_attempts": 3, "mode": "standard"},
            s3={"addressing_style": addressing_style, "payload_signing_enabled": False},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            max_pool_connections=max_pool_connections,
        )
        self._internal = cast(
            Any,
            boto3.client(
                "s3",
                endpoint_url=internal_endpoint,
                aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key,
                region_name=region,
                config=config,
            ),
        )
        # Client thứ hai chỉ khác endpoint: URL ký phải trỏ tới host mà client
        # ngoài container gọi được. Với Viettel hai endpoint bằng nhau — đây là
        # S3 thật, không có khái niệm "nội bộ container" như MinIO trước đây.
        self._public = cast(
            Any,
            boto3.client(
                "s3",
                endpoint_url=public_endpoint,
                aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key,
                region_name=region,
                config=config,
            ),
        )
        self._bucket = bucket
        self._prefix = normalize_prefix(key_prefix)
        self._ttl_seconds = presigned_url_ttl_seconds
        self._annotation_preview_cache = BoundedTtlCache[bytes](
            ANNOTATION_PREVIEW_CACHE_BYTES,
            ANNOTATION_PREVIEW_CACHE_TTL_SECONDS,
        )

    @property
    def bucket(self) -> str:
        return self._bucket

    @property
    def raw_root(self) -> str:
        return f"{self._prefix}raw/"

    @property
    def blobs_root(self) -> str:
        return f"{self._prefix}blobs/"

    @property
    def curated_root(self) -> str:
        return f"{self._prefix}curated/"

    def ensure_buckets(self, attempts: int, delay_seconds: float) -> None:
        self._ensure_bucket(self._bucket, attempts, delay_seconds)

    def _ensure_bucket(self, bucket: str, attempts: int, delay_seconds: float) -> None:
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                self._internal.head_bucket(Bucket=bucket)
                return
            except ClientError as error:
                status, _, _ = client_error_details(error)
                if status not in (403, 404):
                    raise RuntimeError(
                        "S3 bucket check failed: "
                        f"bucket={bucket!r}, status={status}, response={error.response!r}"
                    ) from error
                if status == 403:
                    # Bucket tồn tại nhưng credential không được HEAD — coi như có.
                    return
                try:
                    self._internal.create_bucket(Bucket=bucket)
                    return
                except ClientError as create_error:
                    _, code, _ = client_error_details(create_error)
                    if code in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                        return
                    raise
                except RETRYABLE_ERRORS as retryable_error:
                    last_error = retryable_error
            except RETRYABLE_ERRORS as retryable_error:
                last_error = retryable_error

            logger.warning(
                "S3 bucket bootstrap failed and will be retried",
                extra={"attempt": attempt, "attempts": attempts, "bucket": bucket},
            )
            if attempt < attempts:
                time.sleep(delay_seconds)
        if last_error is None:
            raise RuntimeError(
                "S3 bucket bootstrap exhausted retries without a retryable error: "
                f"bucket={bucket!r}, attempts={attempts}"
            )
        raise last_error

    def check(self) -> None:
        try:
            self._internal.head_bucket(Bucket=self._bucket)
        except ClientError as error:
            status, code, message = client_error_details(error)
            raise RuntimeError(
                "S3 health check failed: "
                f"bucket={self._bucket!r}, status={status}, code={code!r}, "
                f"message={message!r}"
            ) from error

    def presign_landing_put(self, landing_key: str) -> str:
        """URL PUT vào landing. Không ký Content-Type: client không cần biết
        media type, server xác định lại từ chính byte ở bước probe."""
        url = self._public.generate_presigned_url(
            ClientMethod="put_object",
            Params={"Bucket": self._bucket, "Key": landing_key},
            ExpiresIn=self._ttl_seconds,
            HttpMethod="PUT",
        )
        return str(url)

    def presign_get(self, bucket: str, key: str) -> str:
        url = self._public.generate_presigned_url(
            ClientMethod="get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=self._ttl_seconds,
            HttpMethod="GET",
        )
        return str(url)

    def presign_internal_get(self, bucket: str, key: str) -> str:
        url = self._internal.generate_presigned_url(
            ClientMethod="get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=self._ttl_seconds,
            HttpMethod="GET",
        )
        return str(url)

    def presign_preview_get(self, bucket: str, key: str) -> str:
        url = self._public.generate_presigned_url(
            ClientMethod="get_object",
            Params={
                "Bucket": bucket,
                "Key": key,
                "ResponseCacheControl": "no-store, max-age=0, must-revalidate",
            },
            ExpiresIn=self._ttl_seconds,
            HttpMethod="GET",
        )
        return str(url)

    def thumbnail_key(self, content_hash_hex: str) -> str:
        return (
            f"{self._prefix}derived/thumbnails/sha256/"
            f"{content_hash_hex[0:2]}/{content_hash_hex[2:4]}/{content_hash_hex}.jpg"
        )

    def thumbnail_exists(self, key: str) -> bool:
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                self._internal.head_object(Bucket=self._bucket, Key=key)
                return True
            except ClientError as error:
                status, code, _ = client_error_details(error)
                if status == 404 or code in ("404", "NoSuchKey", "NotFound"):
                    return False
                last_error = error
            except RETRYABLE_ERRORS as error:
                last_error = error
            logger.warning(
                "S3 thumbnail existence check failed and will be retried",
                extra={"attempt": attempt, "attempts": 3, "bucket": self._bucket, "key": key},
            )
            if attempt < 3:
                time.sleep(float(2 ** (attempt - 1)))
        if last_error is None:
            raise RuntimeError(
                "S3 thumbnail existence check exhausted retries without an error: "
                f"bucket={self._bucket!r}, key={key!r}"
            )
        raise last_error

    def object_size(self, bucket: str, key: str) -> int:
        try:
            response = self._internal.head_object(Bucket=bucket, Key=key)
        except ClientError as error:
            status, code, message = client_error_details(error)
            raise ObjectMissingError(
                "S3 object cannot be sized: "
                f"bucket={bucket!r}, key={key!r}, status={status}, "
                f"code={code!r}, message={message!r}"
            ) from error
        return int(response["ContentLength"])

    def read_range(self, bucket: str, key: str, start: int, length: int) -> bytes:
        """Đọc [start, start+length) qua HTTP Range GET — dùng cho pyarrow đọc
        Parquet theo row-group thay vì tải nguyên file vào RAM. `length <= 0`
        trả bytes rỗng ngay, không gọi S3 (Range đầu rỗng làm một số backend
        S3-compatible trả lỗi thay vì 0 byte)."""
        if length <= 0:
            return b""
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                response = self._internal.get_object(
                    Bucket=bucket, Key=key, Range=f"bytes={start}-{start + length - 1}"
                )
                body = response["Body"]
                try:
                    return body.read()
                finally:
                    body.close()
            except ClientError as error:
                status, code, message = client_error_details(error)
                if status == 404 or code in ("404", "NoSuchKey", "NotFound"):
                    raise ObjectMissingError(
                        "S3 object cannot be read: "
                        f"bucket={bucket!r}, key={key!r}, status={status}, "
                        f"code={code!r}, message={message!r}"
                    ) from error
                last_error = error
            except RETRYABLE_ERRORS as error:
                last_error = error
            logger.warning(
                "S3 range read failed and will be retried",
                extra={"attempt": attempt, "attempts": 3, "bucket": bucket, "key": key},
            )
            if attempt < 3:
                time.sleep(float(2 ** (attempt - 1)))
        if last_error is None:
            raise RuntimeError(
                "S3 range read exhausted retries without a retryable error: "
                f"bucket={bucket!r}, key={key!r}"
            )
        raise last_error

    # ── Multipart upload: đường DUY NHẤT đưa file lớn vào S3 mà không chạm đĩa ──
    # put_object() cần cả object trong RAM hoặc một file trên đĩa; multipart
    # cho phép đẩy từng phần ngay khi tải xong phần đó, nên bộ nhớ tối đa là
    # (số luồng × kích thước phần) chứ không phải kích thước file.
    def create_multipart(self, bucket: str, key: str, content_type: str) -> str:
        response = self._internal.create_multipart_upload(
            Bucket=bucket, Key=key, ContentType=content_type
        )
        return str(response["UploadId"])

    def find_multipart(self, bucket: str, key: str) -> str | None:
        """UploadId của lượt multipart dở dang MỚI NHẤT cho `key`, nếu có.

        Đây là thứ cho phép nối lại một lượt tải file lớn: các phần đã upload
        vẫn nằm nguyên phía S3 sau khi process chết, chỉ cần tìm lại upload_id
        là dùng tiếp được. Không có nó thì hỏng ở 90% của 68 GB nghĩa là tải
        lại toàn bộ 61 GB đã xong.

        Lấy cái MỚI NHẤT khi có nhiều: các lượt cũ hơn là rác từ những lần
        trước, và lifecycle rule dataset-hub-abort-incomplete-multipart sẽ dọn.
        """
        try:
            response = self._internal.list_multipart_uploads(Bucket=bucket, Prefix=key)
        except ClientError:
            # Không liệt kê được thì coi như không có — tải lại từ đầu vẫn
            # đúng, chỉ chậm. Không được để việc này làm hỏng cả lượt tải.
            return None
        uploads = [u for u in response.get("Uploads", []) if u.get("Key") == key]
        if not uploads:
            return None
        newest = max(uploads, key=lambda u: u["Initiated"])
        return str(newest["UploadId"])

    def completed_parts(self, bucket: str, key: str, upload_id: str) -> dict[int, str]:
        """{số phần: ETag} của những phần ĐÃ upload xong trong một lượt.

        S3 là bên giữ sự thật ở đây, không phải sổ sách của ta: phần nào đã
        nhận đủ byte thì nó có ETag. Nên nối lại không cần trạng thái riêng
        nào cả — hỏi S3 là biết còn thiếu phần nào.
        """
        parts: dict[int, str] = {}
        marker = 0
        while True:
            response = self._internal.list_parts(
                Bucket=bucket, Key=key, UploadId=upload_id, PartNumberMarker=marker
            )
            for part in response.get("Parts", []):
                parts[int(part["PartNumber"])] = str(part["ETag"])
            if not response.get("IsTruncated"):
                return parts
            marker = int(response["NextPartNumberMarker"])

    def upload_part(
        self, bucket: str, key: str, upload_id: str, part_number: int, body: bytes
    ) -> str:
        """Trả về ETag của phần — complete_multipart() cần đủ bộ (số, ETag).

        Retry ở đây chứ không để tầng trên lo: một phần hỏng giữa chừng chỉ
        cần gửi lại chính nó, trong khi tầng trên mà bỏ cuộc thì mất công tải
        lại toàn bộ phần đó từ nguồn ngoài.
        """
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                response = self._internal.upload_part(
                    Bucket=bucket,
                    Key=key,
                    UploadId=upload_id,
                    PartNumber=part_number,
                    Body=body,
                )
                return str(response["ETag"])
            except RETRYABLE_ERRORS as error:
                last_error = error
            except ClientError as error:
                last_error = error
            logger.warning(
                "S3 upload_part failed and will be retried",
                extra={"attempt": attempt, "part": part_number, "key": key},
            )
            if attempt < 3:
                time.sleep(float(2 ** (attempt - 1)))
        raise last_error if last_error else RuntimeError("upload_part exhausted retries")

    def complete_multipart(
        self, bucket: str, key: str, upload_id: str, parts: list[tuple[int, str]]
    ) -> None:
        """`parts` PHẢI sắp xếp tăng dần theo số phần — S3 từ chối nếu không."""
        self._internal.complete_multipart_upload(
            Bucket=bucket,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={
                "Parts": [
                    {"PartNumber": number, "ETag": etag} for number, etag in sorted(parts)
                ]
            },
        )

    def abort_multipart(self, bucket: str, key: str, upload_id: str) -> None:
        """Bỏ dở một multipart. BẮT BUỘC gọi khi thất bại: phần đã upload vẫn
        chiếm dung lượng và TÍNH TIỀN cho tới khi bị abort, nhưng không hiện
        ra trong danh sách object nên không ai thấy để dọn."""
        try:
            self._internal.abort_multipart_upload(
                Bucket=bucket, Key=key, UploadId=upload_id
            )
        except ClientError:
            logger.exception(
                "could not abort multipart upload; parts may linger and cost storage",
                extra={"bucket": bucket, "key": key, "upload_id": upload_id},
            )

    def download_comparison_object(self, bucket: str, key: str, path: Path) -> None:
        """Stream immutable labels to disk; never buffer a whole artifact in RAM."""
        for attempt in range(1, 4):
            try:
                self._internal.download_file(bucket, key, str(path))
                return
            except (ClientError, *RETRYABLE_ERRORS) as error:
                logger.warning("Comparison artifact download failed", extra={"bucket": bucket, "key": key, "attempt": attempt, "error": str(error)})
                if attempt == 3:
                    raise
                time.sleep(attempt)

    def read_object(self, bucket: str, key: str, max_bytes: int, limit_name: str) -> bytes:
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                response = self._internal.get_object(Bucket=bucket, Key=key)
                body = response["Body"]
                try:
                    content = body.read(max_bytes + 1)
                finally:
                    body.close()
                if len(content) > max_bytes:
                    raise ObjectTooLargeError(
                        "S3 object exceeds the configured read limit: "
                        f"bucket={bucket!r}, key={key!r}, limit_name={limit_name!r}, "
                        f"limit={max_bytes}"
                    )
                return content
            except ClientError as error:
                status, code, message = client_error_details(error)
                if status == 404 or code in ("404", "NoSuchKey", "NotFound"):
                    raise ObjectMissingError(
                        "S3 object cannot be read: "
                        f"bucket={bucket!r}, key={key!r}, status={status}, "
                        f"code={code!r}, message={message!r}"
                    ) from error
                last_error = error
            except RETRYABLE_ERRORS as error:
                last_error = error
            logger.warning(
                "S3 object read failed and will be retried",
                extra={
                    "attempt": attempt,
                    "attempts": 3,
                    "bucket": bucket,
                    "key": key,
                    "limit_name": limit_name,
                },
            )
            if attempt < 3:
                time.sleep(float(2 ** (attempt - 1)))
        if last_error is None:
            raise RuntimeError(
                "S3 object read exhausted retries without an error: "
                f"bucket={bucket!r}, key={key!r}"
            )
        raise last_error

    def read_annotation_preview(
        self,
        bucket: str,
        key: str,
        max_bytes: int,
        limit_name: str,
        expected_sha256: str,
        expected_size: int,
    ) -> bytes:
        def load_verified() -> bytes:
            errors: list[str] = []
            for attempt in range(1, 4):
                content = self.read_object(bucket, key, max_bytes, limit_name)
                actual_sha256 = hashlib.sha256(content).hexdigest()
                if len(content) == expected_size and actual_sha256 == expected_sha256:
                    return content
                errors.append(
                    f"attempt={attempt}, bytes={len(content)}, sha256={actual_sha256}"
                )
                logger.warning(
                    "S3 annotation integrity check failed and will be retried",
                    extra={
                        "attempt": attempt,
                        "attempts": 3,
                        "bucket": bucket,
                        "key": key,
                        "expected_size": expected_size,
                        "actual_size": len(content),
                        "expected_sha256": expected_sha256,
                        "actual_sha256": actual_sha256,
                    },
                )
                if attempt < 3:
                    time.sleep(float(2 ** (attempt - 1)))
            raise ObjectIntegrityError(
                "S3 annotation failed integrity verification after 3 attempts: "
                f"bucket={bucket!r}, key={key!r}, expected_bytes={expected_size}, "
                f"expected_sha256={expected_sha256!r}, reads={errors!r}"
            )

        return self._annotation_preview_cache.get_or_load(
            f"{bucket}/{key}/{expected_sha256}/{expected_size}",
            load_verified,
            len,
        )

    def put_thumbnail(self, key: str, content: bytes) -> None:
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                self._internal.put_object(
                    Bucket=self._bucket,
                    Key=key,
                    Body=content,
                    ContentType="image/jpeg",
                    CacheControl="no-store, max-age=0, must-revalidate",
                    Metadata={"derived": "thumbnail-v1"},
                )
                return
            except (ClientError, *RETRYABLE_ERRORS) as error:
                last_error = error
            logger.warning(
                "S3 thumbnail write failed and will be retried",
                extra={"attempt": attempt, "attempts": 3, "bucket": self._bucket, "key": key},
            )
            if attempt < 3:
                time.sleep(float(2 ** (attempt - 1)))
        if last_error is None:
            raise RuntimeError(
                "S3 thumbnail write exhausted retries without an error: "
                f"bucket={self._bucket!r}, key={key!r}"
            )
        raise last_error

    def read_landing(self, landing_key: str, max_bytes: int, limit_name: str) -> bytes:
        return self._read_landing_bytes(landing_key, max_bytes, limit_name, 1)

    def read_annotation_landing(self, landing_key: str, max_bytes: int) -> bytes:
        return self._read_landing_bytes(landing_key, max_bytes, "MAX_ANNOTATION_BYTES", 0)

    def _read_landing_bytes(
        self,
        landing_key: str,
        max_bytes: int,
        limit_name: str,
        minimum_bytes: int,
    ) -> bytes:
        try:
            response = self._internal.get_object(Bucket=self._bucket, Key=landing_key)
        except ClientError as error:
            status, code, message = client_error_details(error)
            raise ObjectMissingError(
                "landing object cannot be read: "
                f"bucket={self._bucket!r}, key={landing_key!r}, status={status}, "
                f"code={code!r}, message={message!r}"
            ) from error
        body = response["Body"]
        try:
            content = body.read(max_bytes + 1)
        finally:
            body.close()
        if len(content) > max_bytes:
            raise ObjectTooLargeError(
                "landing object exceeds configured byte limit: "
                f"key={landing_key!r}, limit_name={limit_name!r}, limit={max_bytes}"
            )
        if len(content) < minimum_bytes:
            raise ObjectMissingError(f"landing object is empty: key={landing_key!r}")
        return content

    def copy_to_cas(
        self,
        landing_key: str,
        content_hash_hex: str,
        media_type: str,
        kind: str,
    ) -> str:
        """CopyObject phía server: byte không đi qua tiến trình này lần thứ hai."""
        key = cas_key(self.blobs_root, kind, content_hash_hex)
        self._internal.copy_object(
            Bucket=self._bucket,
            Key=key,
            CopySource={"Bucket": self._bucket, "Key": landing_key},
            MetadataDirective="REPLACE",
            ContentType=media_type,
            Metadata={"sha256": content_hash_hex},
        )
        return key

    def put_to_cas(
        self, content: bytes, content_hash_hex: str, media_type: str, kind: str
    ) -> str:
        """Ghi THẲNG byte vào CAS — dùng khi nội dung không phải nguyên byte đã
        nằm ở landing_key (vd file COCO đã được dựng lại sau khi merge), nên
        không dùng copy_to_cas() được: copy_to_cas() copy nguyên object tại
        landing_key phía server, byte truyền vào Python không hề được ghi."""
        key = cas_key(self.blobs_root, kind, content_hash_hex)
        self._internal.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=content,
            ContentType=media_type,
            Metadata={"sha256": content_hash_hex},
        )
        return key

    def put_landing(self, landing_key: str, content: bytes, media_type: str) -> None:
        """Ghi thẳng vào landing. Dùng cho upload từ trình duyệt, nơi không dùng
        được presigned PUT vì thiếu CORS trên bucket dùng chung."""
        self._internal.put_object(
            Bucket=self._bucket,
            Key=landing_key,
            Body=content,
            ContentType=media_type,
        )

    def move_to_quarantine(self, landing_key: str, batch_id: str) -> str:
        relative = landing_key.removeprefix(self.raw_root)
        key = f"{self.raw_root}quarantine/{batch_id}/{relative}"
        self._internal.copy_object(
            Bucket=self._bucket,
            Key=key,
            CopySource={"Bucket": self._bucket, "Key": landing_key},
        )
        self._internal.delete_object(Bucket=self._bucket, Key=landing_key)
        return key

    def put_curated(self, key: str, content: bytes, media_type: str) -> str:
        self._internal.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=content,
            ContentType=media_type,
        )
        return f"s3://{self._bucket}/{key}"

    def delete_landing(self, landing_key: str) -> None:
        self.delete_object(landing_key)

    def delete_object(self, key: str) -> None:
        """Xoá một key BẤT KỲ trong bucket của mình.

        Tách khỏi delete_landing() vì việc dọn dẹp (scripts/maintain_iceberg.py:
        data file mồ côi, members.parquet di sản) không nằm ở vùng landing —
        gọi delete_landing() cho chúng đọc lên như thể đang xoá nhầm chỗ.
        """
        self._internal.delete_object(Bucket=self._bucket, Key=key)

    def list_objects(self, bucket: str, prefix: str) -> list[tuple[str, int, float]]:
        """Liệt kê object ở một bucket BẤT KỲ, dùng cho nguồn ingest xa.

        Tách khỏi `list_landing` vì bucket ở đây không phải bucket của mình —
        credential Viettel bị whitelist theo tên bucket nên gọi sang bucket khác
        sẽ ném ClientError, và người gọi cần thấy lỗi đó chứ không phải một danh
        sách rỗng.
        """
        keys: list[tuple[str, int, float]] = []
        paginator = self._internal.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for entry in page.get("Contents", []):
                keys.append(
                    (str(entry["Key"]), int(entry["Size"]), entry["LastModified"].timestamp())
                )
        return keys

    def list_landing(self, prefix: str) -> list[tuple[str, int, float]]:
        keys: list[tuple[str, int, float]] = []
        paginator = self._internal.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
            for entry in page.get("Contents", []):
                keys.append(
                    (
                        str(entry["Key"]),
                        int(entry["Size"]),
                        entry["LastModified"].timestamp(),
                    )
                )
        return keys
