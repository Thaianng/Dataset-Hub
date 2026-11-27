"""Typed artifacts for atomic source and canonical annotation registration."""

from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from storage_api.models import AnnotationCommitRequest, Sha256Hex


class NormalizationImage(BaseModel):
    model_config = ConfigDict(frozen=True)
    content_sha256: Sha256Hex
    # None với audio: chỉ nhãn không gian (COCO) mới cần kích thước.
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    mime: str


@dataclass(frozen=True)
class NormalizedAnnotation:
    content: bytes
    annotation_format: str
    media_type: str
    original_name: str
    original_path: str
    assets: list[str]
    metadata: dict[str, JsonValue]


@dataclass(frozen=True)
class AnnotationArtifact:
    request: AnnotationCommitRequest
    content_sha256: bytes
    s3_bucket: str
    s3_key: str
    size_bytes: int
    assets: list[bytes]
    review_status: str


class NormalizationReport(BaseModel):
    dataset_id: UUID
    normalized_sets: int
    unchanged_sets: int
    source_bytes: int
    canonical_bytes: int
