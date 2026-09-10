import io

from PIL import Image, ImageOps, UnidentifiedImageError

THUMBNAIL_EDGE_PIXELS = 256
THUMBNAIL_JPEG_QUALITY = 72
MAX_THUMBNAIL_BYTES = 1_048_576


def create_thumbnail(content: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(content)) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail(
                (THUMBNAIL_EDGE_PIXELS, THUMBNAIL_EDGE_PIXELS),
                Image.Resampling.LANCZOS,
            )
            if image.mode in ("RGBA", "LA"):
                rgba = image.convert("RGBA")
                flattened = Image.new("RGB", rgba.size, "white")
                flattened.paste(rgba, mask=rgba.getchannel("A"))
                output_image = flattened
            else:
                output_image = image.convert("RGB")
            output = io.BytesIO()
            output_image.save(
                output,
                format="JPEG",
                quality=THUMBNAIL_JPEG_QUALITY,
                optimize=True,
            )
    except (OSError, UnidentifiedImageError) as error:
        raise ValueError(f"could not generate image thumbnail: reason={str(error)!r}") from error
    result = output.getvalue()
    if len(result) > MAX_THUMBNAIL_BYTES:
        raise ValueError(
            "generated thumbnail exceeds its size limit: "
            f"size_bytes={len(result)}, limit={MAX_THUMBNAIL_BYTES}"
        )
    return result
