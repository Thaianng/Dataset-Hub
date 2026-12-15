"""Render an image with its labels for a reviewer (person or model) to check by eye.

Labels are expressed in the frame annotators saw: the stored image made upright by its own EXIF
orientation, then transposed by the Hub orientation correction (see image_orientation.py).
"""

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageOps
from storage_api.image_orientation import TRANSPOSE

# Vision models read images best up to about 1568 px on the long side; larger only costs tokens.
MAX_SIDE = 1568
MIN_CROP_SIDE = 800
PALETTE = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6", "#9a6324",
           "#800000", "#469990", "#000075", "#bfef45"]

Point = tuple[float, float]
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Shape:
    number: int
    category: str
    polygons: list[list[Point]]
    box: Box | None


def shape(number: int, annotation: dict[str, object]) -> Shape:
    """Geometry of one COCO annotation; polygons first, bbox from them when absent."""
    polygons: list[list[Point]] = []
    segmentation = annotation.get("segmentation")
    if isinstance(segmentation, list):
        for flat in segmentation:
            if isinstance(flat, list) and len(flat) >= 6 and all(isinstance(v, (int, float)) for v in flat):
                polygons.append([(flat[i], flat[i + 1]) for i in range(0, len(flat) - 1, 2)])
    box: Box | None = None
    raw = annotation.get("bbox")
    if isinstance(raw, list) and len(raw) == 4 and all(isinstance(v, (int, float)) for v in raw):
        box = (raw[0], raw[1], raw[0] + raw[2], raw[1] + raw[3])
    elif polygons:
        points = [point for polygon in polygons for point in polygon]
        box = (min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points), max(y for _, y in points))
    category = annotation.get("category_name", annotation.get("category_id"))
    return Shape(number, str(category), polygons, box)


def upright(content: bytes, orientation: int) -> Image.Image:
    with Image.open(io.BytesIO(content)) as source:
        image = ImageOps.exif_transpose(source)
        image.load()
    if orientation in TRANSPOSE:
        image = image.transpose(TRANSPOSE[orientation])
    return image


def colour(category: str) -> str:
    return PALETTE[int(hashlib.md5(category.encode(), usedforsecurity=False).hexdigest(), 16) % len(PALETTE)]


def draw_shapes(image: Image.Image, shapes: list[Shape]) -> Image.Image:
    base = image.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    width = max(2, round(max(base.size) / 500))
    font = ImageFont.load_default(size=max(14, round(max(base.size) / 70)))
    for item in shapes:
        tint = colour(item.category)
        for polygon in item.polygons:
            draw.polygon(polygon, outline=tint, width=width)
        if item.box is None:
            continue
        if not item.polygons:
            draw.rectangle(item.box, outline=tint, width=width)
        tag = str(item.number)
        left, top, right, bottom = draw.textbbox((0, 0), tag, font=font)
        lift = bottom - top + 4
        anchor = (item.box[0], item.box[1] - lift if item.box[1] - lift >= 0 else item.box[1])
        left, top, right, bottom = draw.textbbox(anchor, tag, font=font)
        draw.rectangle((left - 2, top - 2, right + 2, bottom + 2), fill=tint)
        draw.text(anchor, tag, fill="white", font=font)
    return Image.alpha_composite(base, overlay)


def crop(image: Image.Image, box: Box) -> tuple[Image.Image, Box]:
    """The box with a margin, enlarged so small text is legible; also the box in crop coordinates."""
    x0, y0, x1, y1 = box
    margin = max(12.0, 0.15 * max(x1 - x0, y1 - y0))
    left, top = max(0, int(x0 - margin)), max(0, int(y0 - margin))
    right, bottom = min(image.width, int(x1 + margin) + 1), min(image.height, int(y1 + margin) + 1)
    if right <= left or bottom <= top:
        raise ValueError(f"Box lies outside the image: box={box}, image={image.size}")
    region = image.crop((left, top, right, bottom))
    factor = MIN_CROP_SIDE / max(region.size)
    if factor > 1:
        region = region.resize((round(region.width * factor), round(region.height * factor)), Image.Resampling.LANCZOS)
    else:
        factor = 1.0
    return region, ((x0 - left) * factor, (y0 - top) * factor, (x1 - left) * factor, (y1 - top) * factor)


def jpeg(image: Image.Image, max_side: int) -> bytes:
    image = image.convert("RGB")
    scale = max_side / max(image.size)
    if scale < 1:
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=88)
    return buffer.getvalue()
