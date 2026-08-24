"""Nạp một thư mục ảnh qua landing bucket.

Khác bản cũ ở một điểm quan trọng: client KHÔNG hash nữa. Trước đây mỗi file bị
đọc hai lần (một lần để hash, một lần để PUT) và cái hash đó server không có
cách nào kiểm chứng. Giờ client chỉ PUT một lần vào landing, còn hash do server
tính từ chính byte đã nằm trên object store — nhanh hơn cho client và là điều
kiện để CAS còn đúng.

Khử trùng vẫn diễn ra, chỉ là ở phía server sau khi đã có hash thật.
"""

import hashlib
import http.client
import logging
import time
import urllib.parse
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from storage_client.api import (
    LandingTarget,
    StorageApiConnector,
    parse_ingest_items,
    parse_landing_targets,
    retry_delay_seconds,
)
from storage_client.checkpoint import CheckpointConnector, FileRecord

logger = logging.getLogger(__name__)

IMAGE_SUFFIXES = frozenset(
    {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".avif", ".heic"}
)


@dataclass(frozen=True)
class UploadSummary:
    scanned_files: int
    resumed_files: int
    uploaded_files: int
    committed_batches: int
    new_images: int
    duplicate_in_lake: int
    quarantined: int
    content_hashes: dict[str, str]
    failed_files: dict[str, str]


def scan_images(
    source: Path,
    checkpoint: CheckpointConnector,
) -> tuple[list[FileRecord], dict[str, str]]:
    source_root = str(source.resolve())
    pending: list[FileRecord] = []
    resumed: dict[str, str] = {}
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        stat = path.stat()
        relative_path = path.relative_to(source).as_posix()
        content_sha256 = checkpoint.committed_hash(
            source_root,
            relative_path,
            stat.st_size,
            stat.st_mtime_ns,
        )
        if content_sha256 is not None:
            resumed[relative_path] = content_sha256
            continue
        pending.append(
            FileRecord(
                source_root=source_root,
                relative_path=relative_path,
                absolute_path=path,
                size_bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
            )
        )
    return pending, resumed


def pages(values: list[FileRecord], page_size: int) -> Iterable[list[FileRecord]]:
    for offset in range(0, len(values), page_size):
        yield values[offset : offset + page_size]


def deterministic_batch_id(landing_keys: list[str]) -> str:
    digest = hashlib.sha256()
    for key in sorted(landing_keys):
        digest.update(key.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()[:32]


def open_http_connection(
    parsed_url: urllib.parse.SplitResult,
) -> http.client.HTTPConnection:
    if parsed_url.hostname is None:
        raise ValueError(f"presigned URL has no hostname: url={parsed_url.geturl()!r}")
    if parsed_url.scheme == "http":
        return http.client.HTTPConnection(parsed_url.hostname, parsed_url.port, timeout=120)
    if parsed_url.scheme == "https":
        return http.client.HTTPSConnection(parsed_url.hostname, parsed_url.port, timeout=120)
    raise ValueError(f"presigned URL scheme must be HTTP or HTTPS: scheme={parsed_url.scheme!r}")


def upload_file_once(
    target: LandingTarget,
    record: FileRecord,
    chunk_size_bytes: int,
) -> None:
    before = record.absolute_path.stat()
    if before.st_size != record.size_bytes or before.st_mtime_ns != record.mtime_ns:
        raise RuntimeError(f"file changed before upload: path={str(record.absolute_path)!r}")
    parsed = urllib.parse.urlsplit(target.url)
    request_path = parsed.path
    if parsed.query:
        request_path = f"{request_path}?{parsed.query}"
    connection = open_http_connection(parsed)
    try:
        connection.putrequest("PUT", request_path)
        for name, value in target.headers.items():
            connection.putheader(name, value)
        connection.putheader("Content-Length", str(record.size_bytes))
        connection.endheaders()
        sent_bytes = 0
        with record.absolute_path.open("rb") as source:
            while chunk := source.read(chunk_size_bytes):
                connection.send(chunk)
                sent_bytes += len(chunk)
        response = connection.getresponse()
        response_body = response.read(65536).decode("utf-8", errors="replace")
        if response.status < 200 or response.status >= 300:
            raise RuntimeError(
                "S3 PUT failed: "
                f"landing_key={target.landing_key!r}, path={str(record.absolute_path)!r}, "
                f"status={response.status}, response={response_body!r}"
            )
        if sent_bytes != record.size_bytes:
            raise RuntimeError(
                "uploaded byte count does not match file size: "
                f"path={str(record.absolute_path)!r}, expected={record.size_bytes}, "
                f"sent={sent_bytes}"
            )
    finally:
        connection.close()


def upload_file_with_retry(
    target: LandingTarget,
    record: FileRecord,
    chunk_size_bytes: int,
    max_attempts: int,
) -> None:
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            upload_file_once(target, record, chunk_size_bytes)
            return
        except (OSError, TimeoutError, http.client.HTTPException, RuntimeError) as error:
            last_error = error
        logger.warning(
            "landing upload failed and will be retried",
            extra={
                "attempt": attempt,
                "attempts": max_attempts,
                "path": str(record.absolute_path),
                "landing_key": target.landing_key,
            },
        )
        if attempt < max_attempts:
            time.sleep(retry_delay_seconds(attempt))
    if last_error is None:
        raise RuntimeError(
            f"landing upload exhausted retries without an error: path={str(record.absolute_path)!r}"
        )
    raise last_error


def upload_directory(
    source: Path,
    dataset_id: UUID,
    source_system: str,
    checkpoint_path: Path,
    api_url: str,
    api_key: str,
    batch_size: int,
    concurrency: int,
    max_attempts: int,
    chunk_size_bytes: int,
) -> UploadSummary:
    if not source.is_dir():
        raise NotADirectoryError(f"image source directory does not exist: path={str(source)!r}")
    if batch_size < 1 or batch_size > 1000:
        raise ValueError(f"batch size must be between 1 and 1000: value={batch_size}")
    if concurrency < 1 or concurrency > 128:
        raise ValueError(f"concurrency must be between 1 and 128: value={concurrency}")
    if max_attempts < 1:
        raise ValueError(f"max attempts must be positive: value={max_attempts}")
    if chunk_size_bytes < 65536:
        raise ValueError(f"chunk size must be at least 65536 bytes: value={chunk_size_bytes}")

    api = StorageApiConnector(api_url, max_attempts, api_key)
    api.require_dataset(dataset_id)
    checkpoint = CheckpointConnector(checkpoint_path)
    try:
        records, resumed_hashes = scan_images(source, checkpoint)
        resumed_files = len(resumed_hashes)
        already_landed = checkpoint.landed_keys(str(source.resolve()), records)
        uploaded_files = 0
        committed_batches = 0
        new_images = 0
        duplicate_in_lake = 0
        quarantined = 0
        content_hashes: dict[str, str] = dict(resumed_hashes)
        failed_files: dict[str, str] = {}

        for page in pages(records, batch_size):
            # File đã lên landing ở lần chạy trước giữ nguyên landing_key và
            # không PUT lại; chỉ những file chưa có key mới cần xin chỗ.
            pending = [record for record in page if record.relative_path not in already_landed]
            keys: dict[str, str] = {
                record.relative_path: already_landed[record.relative_path]
                for record in page
                if record.relative_path in already_landed
            }
            if pending:
                presign = api.post(
                    "/v1/uploads/presign",
                    {
                        "dataset_id": str(dataset_id),
                        "source_system": source_system,
                        "items": [{"original_name": record.relative_path} for record in pending],
                    },
                )
                targets = parse_landing_targets(presign)
                if len(targets) != len(pending):
                    raise RuntimeError(
                        "presign response item count does not match request: "
                        f"requested={len(pending)}, returned={len(targets)}"
                    )
                with ThreadPoolExecutor(max_workers=concurrency) as executor:
                    list(
                        executor.map(
                            lambda pair: upload_file_with_retry(
                                pair[0], pair[1], chunk_size_bytes, max_attempts
                            ),
                            zip(targets, pending, strict=True),
                        )
                    )
                uploaded_files += len(pending)
                checkpoint.mark_landed(
                    [
                        (record, target.landing_key)
                        for record, target in zip(pending, targets, strict=True)
                    ]
                )
                keys.update(
                    {
                        record.relative_path: target.landing_key
                        for record, target in zip(pending, targets, strict=True)
                    }
                )

            page_keys = [keys[record.relative_path] for record in page]
            # batch_id tất định theo landing key của lô: chạy lại đúng lô này
            # phát lại cùng một batch, server trả con số cũ thay vì nạp lại.
            batch_id = deterministic_batch_id(page_keys)
            report = api.post(
                "/v1/ingest/commit",
                {
                    "batch_id": batch_id,
                    "dataset_id": str(dataset_id),
                    "source_system": source_system,
                    "items": [
                        {
                            "landing_key": keys[record.relative_path],
                            "original_name": Path(record.relative_path).name,
                            "original_path": str(record.absolute_path),
                            "attrs": {"relative_path": record.relative_path},
                        }
                        for record in page
                    ],
                },
            )
            committed_batches += 1
            new_images += int(report.get("n_new", 0) or 0)
            duplicate_in_lake += int(report.get("n_dup_in_lake", 0) or 0)
            quarantined += int(report.get("n_corrupt", 0) or 0)
            ingest_items = parse_ingest_items(report)
            if len(ingest_items) != len(page):
                raise RuntimeError(
                    "ingest response item count does not match request: "
                    f"requested={len(page)}, returned={len(ingest_items)}"
                )
            committed: list[tuple[FileRecord, str]] = []
            for result in ingest_items:
                if result.item_index < 0 or result.item_index >= len(page):
                    raise RuntimeError(
                        f"ingest response item index is out of range: item={result!r}"
                    )
                record = page[result.item_index]
                expected_key = keys[record.relative_path]
                if result.landing_key != expected_key:
                    raise RuntimeError(
                        "ingest response landing key does not match request: "
                        f"expected={expected_key!r}, actual={result.landing_key!r}"
                    )
                if result.status == "quarantined":
                    if result.error is None:
                        raise RuntimeError(
                            f"quarantined ingest item has no error: item={result!r}"
                        )
                    failed_files[record.relative_path] = result.error
                    continue
                if result.content_sha256 is None:
                    raise RuntimeError(
                        f"committed ingest item has no content hash: item={result!r}"
                    )
                content_hashes[record.relative_path] = result.content_sha256
                committed.append((record, result.content_sha256))
            checkpoint.mark_committed(committed, batch_id)

        return UploadSummary(
            scanned_files=len(records) + resumed_files,
            resumed_files=resumed_files,
            uploaded_files=uploaded_files,
            committed_batches=committed_batches,
            new_images=new_images,
            duplicate_in_lake=duplicate_in_lake,
            quarantined=quarantined,
            content_hashes=content_hashes,
            failed_files=failed_files,
        )
    finally:
        checkpoint.close()
