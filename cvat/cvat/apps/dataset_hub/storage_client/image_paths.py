"""Portable media names used by canonical Hub annotations and downloads.

Images live under images/, audio recordings under audio/; both are named by
content checksum so labels never depend on the uploader's file names."""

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

AUDIO_EXTENSIONS: dict[str, str] = {
    "audio/wav": "wav",
    "audio/mpeg": "mp3",
    "audio/flac": "flac",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/aac": "aac",
    "audio/x-ms-wma": "wma",
    "audio/webm": "webm",
}

# Recording suffixes the Hub accepts into an audio dataset (it decodes each file to verify it).
AUDIO_SUFFIXES = frozenset({".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wma", ".webm"})


def canonical_image_path(digest: str, mime: str) -> str:
    folder, extension = "images", IMAGE_EXTENSIONS.get(mime)
    if extension is None and mime in AUDIO_EXTENSIONS:
        folder, extension = "audio", AUDIO_EXTENSIONS[mime]
    if extension is None:
        raise ValueError(
            f"Cannot create a canonical image path: sha256={digest}, mime={mime}"
        )
    if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise ValueError(f"Invalid image checksum for canonical path: {digest!r}")
    return f"{folder}/{digest}.{extension}"
