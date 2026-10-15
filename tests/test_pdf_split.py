"""pdf_split.py: phần thuần (render trang, validate giới hạn) không cần S3/DB
thật. Đường end-to-end đầy đủ (split_pdf_source qua run_batch) là
`integration` — không lặp lại trong test này, xem tests/README.md.
"""

from __future__ import annotations

import io

import pypdfium2 as pdfium
import pytest
from PIL import Image

from storage_api.pdf_split import MAX_DPI, MAX_PDF_PAGES, MIN_DPI, RENDER_DPI, RENDER_SCALE, PdfSplitError, _render_page, count_pdf_pages, render_pdf_page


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


def test_render_pdf_page_returns_one_page_and_the_page_count() -> None:
    png, n_pages = render_pdf_page(_make_pdf_bytes(3), 2)
    assert n_pages == 3
    with Image.open(io.BytesIO(png)) as image:
        assert image.format == "PNG"


@pytest.mark.parametrize("page", [0, 4])
def test_render_pdf_page_rejects_a_page_outside_the_pdf(page: int) -> None:
    with pytest.raises(PdfSplitError):
        render_pdf_page(_make_pdf_bytes(3), page)


def test_render_pdf_page_rejects_bytes_that_are_not_a_pdf() -> None:
    with pytest.raises(PdfSplitError):
        render_pdf_page(b"not a pdf", 1)


def test_render_pdf_page_with_width_returns_a_jpeg_thumbnail() -> None:
    thumbnail, n_pages = render_pdf_page(_make_pdf_bytes(2, size=(200, 300)), 1, width=120)
    assert n_pages == 2
    with Image.open(io.BytesIO(thumbnail)) as image:
        assert image.format == "JPEG"
        assert image.width == 120


def test_render_pdf_page_honours_the_requested_dpi() -> None:
    assert MIN_DPI <= RENDER_DPI <= MAX_DPI
    png, _ = render_pdf_page(_make_pdf_bytes(1, size=(200, 300)), 1, dpi=300)
    rendered = Image.open(io.BytesIO(png))
    assert abs(rendered.size[0] - round(200 * 300 / 72)) <= 1
    assert abs(rendered.size[1] - round(300 * 300 / 72)) <= 1


def test_render_pdf_page_is_safe_to_call_from_many_threads() -> None:
    # PDFium is not thread-safe; without the lock this fails with "Failed to load page" or aborts the process.
    from concurrent.futures import ThreadPoolExecutor
    pdf_bytes = _make_pdf_bytes(4)
    with ThreadPoolExecutor(8) as pool:
        sizes = list(pool.map(lambda page: len(render_pdf_page(pdf_bytes, page % 4 + 1, 120 if page % 2 else None)[0]), range(32)))
    assert all(size > 0 for size in sizes)


def test_count_pdf_pages_counts_and_rejects_broken_files() -> None:
    assert count_pdf_pages(_make_pdf_bytes(4)) == 4
    with pytest.raises(PdfSplitError):
        count_pdf_pages(b"not a pdf")
