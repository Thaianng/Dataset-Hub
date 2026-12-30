"""Write a Hub orientation correction (an EXIF orientation code) into the pixels of a downloaded image."""

import io

from PIL import Image, ImageOps

TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def rotate_image(image: Image.Image, orientation: int) -> Image.Image:
    """The image people should see: EXIF orientation first, then the Hub correction. Keeps the format name."""
    source_format = image.format
    upright = ImageOps.exif_transpose(image)
    if orientation != 1:
        upright = upright.transpose(TRANSPOSE[orientation])
    upright.format = source_format
    return upright


def rotated_file(content: bytes, orientation: int) -> bytes:
    """An image file with its orientation written into the pixels, in the format it was stored in."""
    with Image.open(io.BytesIO(content)) as stored:
        stored.load()
        shown = rotate_image(stored, orientation)
    output = io.BytesIO()
    kind = shown.format or "PNG"
    if kind == "JPEG":
        shown.save(output, format=kind, quality=95, subsampling=0, icc_profile=stored.info.get("icc_profile"))
    elif kind == "TIFF":
        shown.save(output, format=kind, compression="tiff_lzw")
    else:
        shown.save(output, format=kind)
    return output.getvalue()
