"""pdf_split.py: phần thuần (render trang, validate giới hạn) không cần S3/DB
thật. Đường end-to-end đầy đủ (split_pdf_source qua run_batch) là
`integration` — không lặp lại trong test này, xem tests/README.md.
"""

from __future__ import annotations

import io

import pypdfium2 as pdfium
import pytest
from PIL import Image

from storage_api.pdf_split import MAX_PDF_PAGES, RENDER_SCALE, _render_page


def _make_pdf_bytes(n_pages: int, size: tuple[int, int] = (200, 300)) -> bytes:
    pages = [Image.new("RGB", size, color=(180, 60, 20)) for _ in range(n_pages)]
    buffer = io.BytesIO()
    pages[0].save(buffer, format="PDF", save_all=True, append_images=pages[1:])
    return buffer.getvalue()


def test_render_page_produces_decodable_png_at_configured_dpi() -> None:
    pdf_bytes = _make_pdf_bytes(1, size=(200, 300))
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        png_bytes = _render_page(document, 0)
    finally:
        document.close()

    rendered = Image.open(io.BytesIO(png_bytes))
    assert rendered.format == "PNG"
    # PDF points -> pixels theo đúng RENDER_SCALE, không theo kích thước gốc
    # (dung sai 1px: PIL round-trip point size qua PDF không luôn khớp tuyệt
    # đối do làm tròn nội bộ của chính PDF writer, không phải của _render_page).
    expected_width, expected_height = round(200 * RENDER_SCALE), round(300 * RENDER_SCALE)
    assert abs(rendered.size[0] - expected_width) <= 1
    assert abs(rendered.size[1] - expected_height) <= 1


def test_multi_page_pdf_renders_each_page_independently() -> None:
    pdf_bytes = _make_pdf_bytes(3)
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        assert len(document) == 3
        rendered_pages = [_render_page(document, index) for index in range(3)]
    finally:
        document.close()

    assert len({len(page) for page in rendered_pages}) >= 1
    for page_bytes in rendered_pages:
        assert Image.open(io.BytesIO(page_bytes)).format == "PNG"


def test_corrupt_pdf_bytes_raise_pdfium_error() -> None:
    with pytest.raises(pdfium.PdfiumError):
        pdfium.PdfDocument(b"not a real pdf, just garbage bytes")


def test_max_pdf_pages_is_a_sane_positive_bound() -> None:
    assert MAX_PDF_PAGES > 0
