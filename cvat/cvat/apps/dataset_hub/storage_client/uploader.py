"""Nạp một thư mục ảnh qua landing bucket.

Khác bản cũ ở một điểm quan trọng: client KHÔNG hash nữa. Trước đây mỗi file bị
đọc hai lần (một lần để hash, một lần để PUT) và cái hash đó server không có
cách nào kiểm chứng. Giờ client chỉ PUT một lần vào landing, còn hash do server
tính từ chính byte đã nằm trên object store — nhanh hơn cho client và là điều
kiện để CAS còn đúng.

Khử trùng vẫn diễn ra, chỉ là ở phía server sau khi đã có hash thật.
"""

import hashlib
import json
import sys
import http.client
import logging
import os
import sqlite3
import time
import urllib.parse
from collections.abc import Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from storage_client.api import (
    LandingTarget,
    StorageApiConnector,
    parse_ingest_items,
    parse_landing_targets,
    retry_delay_seconds,
    validate_json_object,
)
from storage_client.source_layout import CustomSource
from storage_client.checkpoint import CheckpointConnector, FileRecord
from storage_client.image_paths import AUDIO_SUFFIXES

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
    content_hashes: Mapping[str, str]
    failed_files: dict[str, str]


class CheckpointHashes(Mapping[str, str]):
    def __init__(self, checkpoint_path: Path, context_key: str) -> None:
        self._checkpoint_path = checkpoint_path
        self._context_key = context_key

    def __getitem__(self, key: str) -> str:
        checkpoint = CheckpointConnector(self._checkpoint_path)
        try:
            return checkpoint.inventory_hashes(self._context_key, [key])[0]
        finally:
            checkpoint.close()

    def __iter__(self) -> Iterator[str]:
        connection = sqlite3.connect(self._checkpoint_path)
        try:
            for row in connection.execute(
                "SELECT relative_path FROM upload_inventory WHERE context_key=? AND status='committed' ORDER BY relative_path",
                (self._context_key,),
            ):
                yield str(row[0])
        finally:
            connection.close()

    def __len__(self) -> int:
        checkpoint = CheckpointConnector(self._checkpoint_path)
        try:
            return checkpoint.inventory_progress(self._context_key)['committed_files']
        finally:
            checkpoint.close()

    def hashes_for(self, paths: list[str]) -> list[str]:
        checkpoint = CheckpointConnector(self._checkpoint_path)
        try:
            return checkpoint.inventory_hashes(self._context_key, paths)
        finally:
            checkpoint.close()


def custom_attrs(relative_path: str, source: CustomSource | None) -> dict[str, object]:
    """Sidecar attrs first, so the CLI's own keys always win."""
    if source is None:
        return {"relative_path": relative_path}
    return {**source.attrs, "relative_path": relative_path,
            "custom_source": source.model_dump(mode="json", exclude={"attrs"})}


def walk_images(source: Path, suffixes: frozenset[str] = IMAGE_SUFFIXES) -> Iterator[FileRecord]:
    """Yield media files below `source`; audio datasets pass AUDIO_SUFFIXES."""
    root = source.resolve()
    source_root = str(root)
    directories = [root]
    while directories:
        directory = directories.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    directories.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False) and Path(entry.name).suffix.lower() in suffixes:
                    stat = entry.stat(follow_symlinks=False)
                    path = Path(entry.path)
                    yield FileRecord(source_root,path.relative_to(root).as_posix(),path,stat.st_size,stat.st_mtime_ns)


def report_progress(api: StorageApiConnector, dataset_id: UUID, session_id: str,
                    status: str, progress: dict[str, int], error: str | None, started_at: float, resumed_bytes: int) -> None:
    elapsed = max(time.monotonic() - started_at, 0.001)
    transferred = max(0, progress["uploaded_bytes"] - resumed_bytes)
    rate = transferred / elapsed
    print(json.dumps({"dataset_id": str(dataset_id), "phase": status, **progress,
        "bytes_per_second": round(rate), "eta_seconds": round((progress["total_bytes"] - progress["uploaded_bytes"]) / rate)
        if rate and status == "uploading" else None, "error": error}), file=sys.stderr, flush=True)
    api.post(f"/v1/datasets/{dataset_id}/upload-sessions/{session_id}/progress",
             {"status":status, **progress, "error":error})


def process_batch(
    api: StorageApiConnector,
    dataset_id: UUID,
    session_id: str,
    payload: dict[str, object],
    poll_seconds: float,
) -> dict[str, object]:
    batch_id = payload.get("batch_id")
    if not isinstance(batch_id, str):
        raise ValueError(f"ingest batch payload has no batch_id: payload={payload!r}")
    path = f"/v1/datasets/{dataset_id}/upload-sessions/{session_id}/batches"
    api.post(path, payload)
    while True:
        state = api.get_required(f"{path}/{batch_id}")
        batch_status = state.get("status")
        if batch_status == "completed":
            report = state.get("report")
            if not isinstance(report, dict):
                raise RuntimeError(
                    f"completed upload batch has no report: batch_id={batch_id!r}, state={state!r}"
                )
            return validate_json_object(report, f"upload batch {batch_id}")
        if batch_status == "failed":
            raise RuntimeError(
                "server failed to process upload batch: "
                f"batch_id={batch_id!r}, error={state.get('error')!r}"
            )
        if batch_status not in {"queued", "running"}:
            raise RuntimeError(
                f"upload batch returned an invalid status: batch_id={batch_id!r}, status={batch_status!r}"
            )
        time.sleep(poll_seconds)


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
    custom_sources: Mapping[str, CustomSource],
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
        raise NotADirectoryError(f"media source directory does not exist: path={str(source)!r}")
    if batch_size < 1 or batch_size > 1000:
        raise ValueError(f"batch size must be between 1 and 1000: value={batch_size}")
    if concurrency < 1 or concurrency > 128:
        raise ValueError(f"concurrency must be between 1 and 128: value={concurrency}")
    if max_attempts < 1:
        raise ValueError(f"max attempts must be positive: value={max_attempts}")
    if chunk_size_bytes < 65536:
        raise ValueError(f"chunk size must be at least 65536 bytes: value={chunk_size_bytes}")

    api = StorageApiConnector(api_url, max_attempts, api_key)
    dataset = api.require_dataset(dataset_id)
    # An audio dataset accepts only recordings, so scan for those instead of images.
    suffixes = AUDIO_SUFFIXES if dataset.get("media_kind") == "audio" else IMAGE_SUFFIXES
    checkpoint = CheckpointConnector(checkpoint_path)
    started_at = time.monotonic()
    resumed_bytes = 0
    session_id: str | None = None
    context_key: str | None = None
    try:
        source_root = str(source.resolve())
        context_key = checkpoint.bind_context(api_url, str(dataset_id), source_root)
        session = api.post(f"/v1/datasets/{dataset_id}/upload-sessions", {
            "client_key":context_key,"source_system":source_system,"source_root":source_root})
        session_id = str(session["session_id"])
        checkpoint.set_session_id(context_key, session_id)
        checkpoint.reset_inventory(context_key)
        inventory_buffer: list[FileRecord] = []
        for record in walk_images(source, suffixes):
            inventory_buffer.append(record)
            if len(inventory_buffer) == 1000:
                checkpoint.add_inventory(context_key, inventory_buffer)
                inventory_buffer.clear()
                report_progress(api,dataset_id,session_id,"scanning",checkpoint.inventory_progress(context_key),None,started_at,resumed_bytes)
        if inventory_buffer:
            checkpoint.add_inventory(context_key, inventory_buffer)
        checkpoint.finish_inventory(context_key)
        initial = checkpoint.inventory_progress(context_key)
        resumed_bytes = initial["uploaded_bytes"]
        report_progress(api,dataset_id,session_id,"uploading",initial,None,started_at,resumed_bytes)
        resumed_files = initial['committed_files']
        uploaded_files = 0
        committed_batches = 0
        new_images = 0
        duplicate_in_lake = 0
        quarantined = 0
        failed_files: dict[str, str] = {}

        while page := checkpoint.inventory_page(context_key, batch_size):
            # File đã lên landing ở lần chạy trước giữ nguyên landing_key và
            # không PUT lại; chỉ những file chưa có key mới cần xin chỗ.
            keys = checkpoint.inventory_landing_keys(context_key,[record.relative_path for record in page])
            pending = [record for record in page if record.relative_path not in keys]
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
                    futures = {executor.submit(upload_file_with_retry,target,record,chunk_size_bytes,max_attempts):(record,target)
                               for record,target in zip(pending,targets,strict=True)}
                    landed: list[tuple[FileRecord, str]] = []
                    upload_errors: list[tuple[FileRecord, Exception]] = []
                    for future in as_completed(futures):
                        record,target = futures[future]
                        try:
                            future.result()
                        except Exception as error:
                            upload_errors.append((record, error))
                        else:
                            landed.append((record, target.landing_key))
                            keys[record.relative_path] = target.landing_key
                    checkpoint.mark_inventory_landed(context_key, landed)
                    uploaded_files += len(landed)
                    if upload_errors:
                        failed_record, upload_error = upload_errors[0]
                        raise RuntimeError(
                            "one or more S3 uploads failed: "
                            f"failed={len(upload_errors)}, first_path={failed_record.relative_path!r}, "
                            f"first_error={type(upload_error).__name__}: {upload_error}"
                        ) from upload_error
                report_progress(api,dataset_id,session_id,"uploading",checkpoint.inventory_progress(context_key),None,started_at,resumed_bytes)

            page_keys = [keys[record.relative_path] for record in page]
            source_metadata = {
                record.relative_path: custom_sources.get(record.relative_path)
                for record in page
            }
            # batch_id tất định theo landing key của lô: chạy lại đúng lô này
            # phát lại cùng một batch, server trả con số cũ thay vì nạp lại.
            batch_id = deterministic_batch_id(page_keys)
            report = process_batch(
                api,
                dataset_id,
                session_id,
                {
                    "batch_id": batch_id,
                    "dataset_id": str(dataset_id),
                    "source_system": source_system,
                    "items": [
                        {
                            "landing_key": keys[record.relative_path],
                            "original_name": Path(record.relative_path).name,
                            "original_path": str(record.absolute_path),
                            "attrs": custom_attrs(record.relative_path, source_metadata[record.relative_path]),
                        }
                        for record in page
                    ],
                },
                1.0,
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
                    checkpoint.mark_inventory_failed(context_key,record,result.error)
                    continue
                if result.content_sha256 is None:
                    raise RuntimeError(
                        f"committed ingest item has no content hash: item={result!r}"
                    )
                committed.append((record, result.content_sha256))
            checkpoint.mark_inventory_committed(context_key,committed)
            report_progress(api,dataset_id,session_id,"uploading",checkpoint.inventory_progress(context_key),None,started_at,resumed_bytes)

        final_progress = checkpoint.inventory_progress(context_key)
        final_status = "completed" if not failed_files else "failed"
        report_progress(api,dataset_id,session_id,final_status,final_progress,
                        None if not failed_files else f"{len(failed_files)} files failed",started_at,resumed_bytes)
        return UploadSummary(
            scanned_files=final_progress['discovered_files'],
            resumed_files=resumed_files,
            uploaded_files=uploaded_files,
            committed_batches=committed_batches,
            new_images=new_images,
            duplicate_in_lake=duplicate_in_lake,
            quarantined=quarantined,
            content_hashes=CheckpointHashes(checkpoint_path,context_key),
            failed_files=failed_files,
        )
    except Exception as error:
        if session_id is not None and context_key is not None:
            try:
                report_progress(api,dataset_id,session_id,"failed",checkpoint.inventory_progress(context_key),str(error)[:4096],started_at,resumed_bytes)
            except Exception as progress_error:
                logger.warning(
                    "upload failed and progress could not be reported",
                    extra={"session_id": session_id, "progress_error": str(progress_error)},
                )
        raise
    finally:
        checkpoint.close()
