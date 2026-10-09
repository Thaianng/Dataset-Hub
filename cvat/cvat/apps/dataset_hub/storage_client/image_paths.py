"""Portable image names used by canonical Hub annotations and downloads."""

import re

IMAGE_EXTENSIONS: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/tiff": "tif",
    "image/mpo": "mpo",
    "image/bmp": "bmp",
    "image/gif": "gif",
}


def canonical_image_path(digest: str, mime: str) -> str:
    extension = IMAGE_EXTENSIONS.get(mime)
    if extension is None:
        raise ValueError(
            f"Cannot create a canonical image path: sha256={digest}, mime={mime}"
        )
    if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise ValueError(f"Invalid image checksum for canonical path: {digest!r}")
    return f"images/{digest}.{extension}"
