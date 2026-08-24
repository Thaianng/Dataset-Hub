"""Nạp một thư mục PDF: PUT nguyên file lên landing (không tách trang ở
client — xem storage_api/pdf_split.py để biết vì sao), rồi gọi
/v1/ingest/pdf-split để server render từng trang thành ảnh.

Tách khỏi uploader.py (upload_directory) cố ý: kế toán checkpoint ở đó giả
định 1 file input = 1 ảnh output (content_sha256 theo relative_path). Một
PDF sinh ra N ảnh — trộn chung sẽ phá giả định đó. Ở đây "đã xong" chỉ có ý
nghĩa mức FILE (đã split thành công chưa), không theo dõi từng trang.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from storage_client.api import StorageApiConnector, parse_landing_targets
from storage_client.checkpoint import FileRecord
from storage_client.uploader import upload_file_with_retry

logger = logging.getLogger(__name__)

PDF_SUFFIX = ".pdf"


@dataclass(frozen=True)
class PdfUploadSummary:
    scanned_files: int
    resumed_files: int
    uploaded_files: int
    split_files: int
    n_pages: int
    n_images_committed: int
    n_images_quarantined: int
    failed_files: dict[str, str]


def scan_pdfs(source: Path) -> list[FileRecord]:
    records: list[FileRecord] = []
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.suffix.lower() != PDF_SUFFIX:
            continue
        stat = path.stat()
        records.append(
            FileRecord(
                source_root=str(source.resolve()),
                relative_path=path.relative_to(source).as_posix(),
                absolute_path=path,
                size_bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
            )
        )
    return records


def _load_split_marker(path: Path) -> set[str]:
    if not path.exists():
        return set()
    try:
        return set(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        # Marker hỏng chỉ nghĩa là mất tính năng resume, không phải mất dữ
        # liệu — split_pdf_source() phía server idempotent theo batch_id nên
        # chạy lại từ đầu vẫn an toàn, chỉ tốn thời gian render lại.
        return set()


def _save_split_marker(path: Path, done: set[str]) -> None:
    path.write_text(json.dumps(sorted(done)), encoding="utf-8")


def upload_pdf_directory(
    source: Path,
    dataset_id: UUID,
    source_system: str,
    created_by: str,
    checkpoint_path: Path,
    api_url: str,
    api_key: str,
    max_attempts: int,
    chunk_size_bytes: int,
) -> PdfUploadSummary:
    if not source.is_dir():
        raise NotADirectoryError(f"PDF source directory does not exist: path={str(source)!r}")

    api = StorageApiConnector(api_url, max_attempts, api_key)
    api.require_dataset(dataset_id)

    records = scan_pdfs(source)
    already_split = _load_split_marker(checkpoint_path)
    pending = [record for record in records if record.relative_path not in already_split]

    uploaded_files = 0
    split_files = 0
    n_pages = 0
    n_images_committed = 0
    n_images_quarantined = 0
    failed_files: dict[str, str] = {}

    for record in pending:
        presign = api.post(
            "/v1/uploads/presign",
            {
                "dataset_id": str(dataset_id),
                "source_system": source_system,
                "items": [{"original_name": record.relative_path}],
            },
        )
        targets = parse_landing_targets(presign)
        if len(targets) != 1:
            raise RuntimeError(
                f"presign response item count does not match request: relative_path={record.relative_path!r}"
            )
        target = targets[0]
        try:
            upload_file_with_retry(target, record, chunk_size_bytes, max_attempts)
            uploaded_files += 1

            result = api.post(
                "/v1/ingest/pdf-split",
                {
                    "dataset_id": str(dataset_id),
                    "source_system": source_system,
                    "landing_key": target.landing_key,
                    "created_by": created_by,
                    "original_name": record.relative_path,
                },
            )
        except Exception as error:  # noqa: BLE001 — 1 PDF lỗi không được chặn PDF khác
            failed_files[record.relative_path] = str(error)
            logger.warning(
                "PDF split failed", extra={"relative_path": record.relative_path, "error": str(error)}
            )
            continue

        split_files += 1
        n_pages += int(result.get("n_pages", 0) or 0)
        n_images_committed += int(result.get("n_images_committed", 0) or 0)
        n_images_quarantined += int(result.get("n_images_quarantined", 0) or 0)
        already_split.add(record.relative_path)
        _save_split_marker(checkpoint_path, already_split)

    return PdfUploadSummary(
        scanned_files=len(records),
        resumed_files=len(records) - len(pending),
        uploaded_files=uploaded_files,
        split_files=split_files,
        n_pages=n_pages,
        n_images_committed=n_images_committed,
        n_images_quarantined=n_images_quarantined,
        failed_files=failed_files,
    )
