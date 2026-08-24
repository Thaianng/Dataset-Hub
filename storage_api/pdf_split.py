"""Tách 1 file PDF đã land trên S3 thành ảnh — mỗi trang là một ảnh riêng
trong registry, đi qua ĐÚNG pipeline ảnh rời (hash SHA-256 -> probe -> dedup
CAS -> alias) không khác gì ảnh upload trực tiếp.

Ranh giới với parquet_split.py: ở đó một row Parquet đã CHỨA SẴN byte ảnh +
nhãn, việc là giải mã đúng cột. Ở đây PDF không có khái niệm "ảnh" cho tới
khi được RENDER — mỗi trang là một bản vẽ vector/raster hỗn hợp, "ảnh của
trang N" chỉ tồn tại sau khi rasterize ở một độ phân giải cụ thể. Vì vậy
không tách được ở client (khác .zip, nơi entry đã là byte ảnh sẵn có) —
PDF phải land NGUYÊN FILE rồi tách ở server, đúng mẫu commit-parquet.

Không dùng PyMuPDF (fitz): license AGPL, không hợp cho service nội bộ đóng
gói lại thành sản phẩm. pypdfium2 bundle sẵn binary PDFium (Apache/BSD),
không cần cài Poppler vào image Docker.

pHash (probe.py::perceptual_hash) đã tự động tính cho MỌI ảnh qua run_batch,
kể cả ảnh render từ PDF — nhưng việc SO KHỚP theo pHash (bắt trang PDF giống
ảnh gốc dù byte khác nhau do PDF re-encode) là một tính năng RIÊNG, chưa bật.
Ở đây chỉ đảm bảo trang PDF có phash64 đúng, sẵn sàng cho bước so khớp đó khi
được thêm.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pypdfium2 as pdfium

from storage_api.database import DatabaseConnector
from storage_api.errors import ObjectMissingError
from storage_api.iceberg import IcebergConnector
from storage_api.ingest import run_batch
from storage_api.models import CommitItem, IngestCommitRequest
from storage_api.s3 import S3Connector, landing_key

logger = logging.getLogger(__name__)

# Ảnh scan tài liệu ở DPI cao dễ vượt MAX_PDF_PAGES x MAX_IMAGE_BYTES nếu để
# PDFium render theo kích thước gốc của trang (có thể là khổ A0 nhúng trong
# PDF). Render cố định ở DPI vừa đủ đọc được chữ, không theo "độ phân giải
# yêu cầu" của PDF (PDF không có khái niệm đó — chỉ có kích thước điểm).
RENDER_DPI = 200
_POINTS_PER_INCH = 72.0
RENDER_SCALE = RENDER_DPI / _POINTS_PER_INCH

# Giới hạn cứng, không phải tinh chỉnh — một PDF vài nghìn trang render hết ở
# 200 DPI tốn nhiều phút CPU và hàng GB RAM tạm; hiếm khi là dữ liệu thật.
MAX_PDF_PAGES = 2000

BATCH_SIZE = 500


class PdfSplitError(ValueError):
    """PDF không mở được hoặc vượt giới hạn. Message đi thẳng ra người dùng."""


@dataclass(frozen=True)
class PdfSplitResult:
    n_pages: int
    n_images_committed: int
    n_images_quarantined: int


def _render_page(document: pdfium.PdfDocument, page_index: int) -> bytes:
    page = document[page_index]
    try:
        bitmap = page.render(scale=RENDER_SCALE)
        try:
            pil_image = bitmap.to_pil()
        finally:
            bitmap.close()
        buffer = io.BytesIO()
        pil_image.save(buffer, format="PNG")
        return buffer.getvalue()
    finally:
        page.close()


def split_pdf_source(
    s3: S3Connector,
    database: DatabaseConnector,
    iceberg: IcebergConnector,
    dataset_id: UUID,
    source_system: str,
    landing_key_value: str,
    created_by: str,
    workers: int,
    max_image_bytes: int,
    max_pdf_bytes: int,
    original_name: str | None = None,
) -> PdfSplitResult:
    """Mở PDF đã land, render từng trang thành PNG, commit qua run_batch()
    theo đúng khuôn ảnh rời — CAS dedup theo byte áp dụng tự nhiên, không cần
    logic riêng ở đây.

    `created_by` không dùng trực tiếp (run_batch không cần) nhưng giữ tham số
    để khớp chữ ký với commit_parquet_source() — hai hàm cùng được gọi từ
    router theo cùng một khuôn tham số, khác đi sẽ khó nhớ hàm nào cần gì.
    """
    database.require_dataset(dataset_id)
    try:
        content = s3.read_object(s3.bucket, landing_key_value, max_pdf_bytes, "MAX_PDF_BYTES")
    except ObjectMissingError:
        raise
    except Exception as error:  # noqa: BLE001 — vượt max_pdf_bytes hay lỗi đọc đều là dữ liệu, không phải crash
        raise PdfSplitError(
            f"could not read landed PDF: landing_key={landing_key_value!r}, "
            f"{type(error).__name__}: {error}"
        ) from error

    try:
        document = pdfium.PdfDocument(content)
    except pdfium.PdfiumError as error:
        raise PdfSplitError(
            f"not a valid PDF file: landing_key={landing_key_value!r}, {error}"
        ) from error

    try:
        n_pages = len(document)
        if n_pages == 0:
            raise PdfSplitError(f"PDF has no pages: landing_key={landing_key_value!r}")
        if n_pages > MAX_PDF_PAGES:
            raise PdfSplitError(
                f"PDF has too many pages: pages={n_pages}, limit={MAX_PDF_PAGES}, "
                f"landing_key={landing_key_value!r}"
            )

        source_pdf_name = original_name or landing_key_value
        moment = datetime.now(UTC)
        n_committed = 0
        n_quarantined = 0

        for start in range(0, n_pages, BATCH_SIZE):
            chunk_indexes = range(start, min(start + BATCH_SIZE, n_pages))
            chunk_items: list[CommitItem] = []
            for page_index in chunk_indexes:
                png_bytes = _render_page(document, page_index)
                page_key = landing_key(
                    s3.raw_root, source_system, f"page-{page_index:05d}.png", moment, uuid4().hex
                )
                s3.put_landing(page_key, png_bytes, "image/png")
                chunk_items.append(
                    CommitItem(
                        landing_key=page_key,
                        original_name=f"{source_pdf_name}#page={page_index + 1}",
                        attrs={
                            "source_pdf": source_pdf_name,
                            "page_index": page_index,
                            "page_count": n_pages,
                        },
                    )
                )

            report = run_batch(
                s3,
                database,
                iceberg,
                IngestCommitRequest(
                    batch_id=f"pdf-{landing_key_value}-{start}",
                    dataset_id=dataset_id,
                    source_system=source_system,
                    items=chunk_items,
                ),
                workers,
                max_image_bytes,
            )
            for item_result in report.items:
                if item_result.status == "quarantined":
                    n_quarantined += 1
                else:
                    n_committed += 1

        return PdfSplitResult(
            n_pages=n_pages, n_images_committed=n_committed, n_images_quarantined=n_quarantined
        )
    finally:
        document.close()
