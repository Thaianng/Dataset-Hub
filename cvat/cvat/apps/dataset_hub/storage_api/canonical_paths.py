"""Portable, collision-free image paths shared by ingestion and consumers."""

import re

from storage_api.errors import AnnotationValidationError

CANONICAL_IMAGE = re.compile(
    r"^(?:images/([0-9a-f]{64})\.(?:jpg|png|webp|tif|bmp|gif|mpo)"
    r"|audio/([0-9a-f]{64})\.(?:wav|mp3|flac|ogg|m4a|aac|wma|webm))$"
)


def canonical_image_path(digest: str, mime: str) -> str:
    from storage_client.image_paths import canonical_image_path as portable_path

    try:
        return portable_path(digest, mime)
    except ValueError as error:
        raise AnnotationValidationError(str(error)) from error


def canonical_image_hash(path: str) -> str | None:
    match = CANONICAL_IMAGE.fullmatch(path.replace("\\", "/"))
    return (match.group(1) or match.group(2)) if match is not None else None
