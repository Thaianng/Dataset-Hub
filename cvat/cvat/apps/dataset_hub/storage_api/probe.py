"""Bước T2 của VERSIONING.md: mở ảnh, xác nhận toàn vẹn, rút metadata.

Media type lấy từ magic bytes qua Pillow, không tin đuôi file. Ảnh không mở
được, quá nhỏ hoặc là bom giải nén đều ném ImageProbeError với lý do đi thẳng
vào bảng quarantine.
"""

import io
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
from PIL import ExifTags, Image

from storage_api.errors import ImageProbeError

MINIMUM_EDGE_PIXELS = 32
EXIF_VALUE_LIMIT = 512
EXIF_ENTRY_LIMIT = 64
PHASH_IMAGE_EDGE = 32
PHASH_HASH_EDGE = 8
EXIF_IFD_TAG = 0x8769
CAPTURE_TAGS = ("DateTimeOriginal", "DateTimeDigitized", "DateTime")

PILLOW_FORMAT_MEDIA_TYPES = {
    "JPEG": "image/jpeg",
    "JPEG2000": "image/jp2",
    "PNG": "image/png",
    "GIF": "image/gif",
    "WEBP": "image/webp",
    "BMP": "image/bmp",
    "TIFF": "image/tiff",
    "ICO": "image/vnd.microsoft.icon",
    "HEIF": "image/heif",
    "AVIF": "image/avif",
}


@dataclass(frozen=True)
class ImageProbe:
    mime: str
    width: int
    height: int
    channels: int
    phash64: int
    exif: dict[str, str]
    capture_ts: datetime | None


def _dct_matrix(size: int) -> np.ndarray:
    indexes = np.arange(size)
    matrix = np.cos(
        np.pi * (2.0 * indexes[None, :] + 1.0) * indexes[:, None] / (2.0 * size)
    )
    matrix[0] /= np.sqrt(2.0)
    return matrix * np.sqrt(2.0 / size)


DCT_MATRIX = _dct_matrix(PHASH_IMAGE_EDGE)


def perceptual_hash(image: Image.Image) -> int:
    """pHash 64 bit, trả về BIGINT có dấu để vừa cột phash64."""
    grey = image.convert("L").resize(
        (PHASH_IMAGE_EDGE, PHASH_IMAGE_EDGE), Image.Resampling.LANCZOS
    )
    pixels = np.asarray(grey, dtype=np.float64)
    coefficients = DCT_MATRIX @ pixels @ DCT_MATRIX.T
    low_frequency = coefficients[:PHASH_HASH_EDGE, :PHASH_HASH_EDGE]
    bits = (low_frequency > np.median(low_frequency)).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value - (1 << 64) if value >= (1 << 63) else value


def parse_capture_timestamp(exif: dict[str, str]) -> datetime | None:
    for tag in CAPTURE_TAGS:
        raw = exif.get(tag)
        if raw is None:
            continue
        try:
            # EXIF không mang timezone; quy ước lưu như UTC và ghi rõ ở README.
            return datetime.strptime(raw.strip(), "%Y:%m:%d %H:%M:%S").replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def extract_exif(image: Image.Image) -> dict[str, str]:
    try:
        raw = image.getexif()
    except Exception:  # noqa: BLE001 — EXIF hỏng không được làm hỏng cả ảnh
        return {}
    if not raw:
        return {}
    merged: dict[int, object] = dict(raw)
    try:
        merged.update(dict(raw.get_ifd(EXIF_IFD_TAG)))
    except Exception:  # noqa: BLE001
        pass
    named: dict[str, str] = {}
    for tag, value in merged.items():
        if len(named) >= EXIF_ENTRY_LIMIT:
            break
        name = ExifTags.TAGS.get(tag, str(tag))
        text = str(value).replace("\x00", "").strip()
        if not text:
            continue
        named[name] = text[:EXIF_VALUE_LIMIT]
    return named


def probe_image(content: bytes) -> ImageProbe:
    try:
        verifier = Image.open(io.BytesIO(content))
        verifier.verify()
        # verify() làm hỏng handle nên phải mở lại để đọc pixel.
        image = Image.open(io.BytesIO(content))
        image.load()
    except Exception as error:  # noqa: BLE001 — mọi lỗi giải mã đều là "corrupt"
        raise ImageProbeError(f"corrupt:{type(error).__name__}") from error

    width, height = image.size
    if width < MINIMUM_EDGE_PIXELS or height < MINIMUM_EDGE_PIXELS:
        raise ImageProbeError("corrupt:too_small")

    exif = extract_exif(image)
    return ImageProbe(
        mime=PILLOW_FORMAT_MEDIA_TYPES.get(
            image.format or "", f"image/{(image.format or 'unknown').lower()}"
        ),
        width=width,
        height=height,
        channels=len(image.getbands()),
        phash64=perceptual_hash(image),
        exif=exif,
        capture_ts=parse_capture_timestamp(exif),
    )
