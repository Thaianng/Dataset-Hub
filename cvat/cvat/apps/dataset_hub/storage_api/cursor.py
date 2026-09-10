import base64
import binascii
import json
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

from storage_api.errors import CursorValidationError


class SearchCursor(BaseModel):
    model_config = ConfigDict(frozen=True)

    ingested_at: datetime
    alias_id: UUID


class AnnotationCursor(BaseModel):
    model_config = ConfigDict(frozen=True)

    created_at: datetime
    annotation_set_id: UUID


def encode_cursor(cursor: SearchCursor) -> str:
    payload = cursor.model_dump_json().encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(encoded: str) -> SearchCursor:
    padding = "=" * (-len(encoded) % 4)
    try:
        payload = base64.b64decode(encoded + padding, altchars=b"-_", validate=True)
        decoded: object = json.loads(payload)
        return SearchCursor.model_validate(decoded)
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValidationError) as error:
        raise CursorValidationError(
            f"search cursor is invalid: cursor={encoded!r}, reason={error}"
        ) from error


def encode_annotation_cursor(cursor: AnnotationCursor) -> str:
    payload = cursor.model_dump_json().encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_annotation_cursor(encoded: str) -> AnnotationCursor:
    padding = "=" * (-len(encoded) % 4)
    try:
        payload = base64.b64decode(encoded + padding, altchars=b"-_", validate=True)
        decoded: object = json.loads(payload)
        return AnnotationCursor.model_validate(decoded)
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValidationError) as error:
        raise CursorValidationError(
            f"annotation cursor is invalid: cursor={encoded!r}, reason={error}"
        ) from error
