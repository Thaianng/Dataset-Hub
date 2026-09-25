"""Persistent comparison index contracts; v2 pins the normalization algorithm."""

from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, JsonValue


class ComparisonIndex(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    index_key: str
    dataset_id: UUID
    version_name: str | None
    kind: Literal["version", "working", "empty"]
    revision: int | None
    state: Literal["queued", "building", "ready", "failed"]
    processed: int
    total: int
    error: str | None


class IndexedLabel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact: str
    reference: str
    revision: dict[str, JsonValue]


class ComparisonSummary(BaseModel):
    images_before: int
    images_after: int
    added_count: int
    removed_count: int
    replaced_count: int
    changed_count: int
    labels_changed_count: int
    metadata_changed_count: int
    labels_before: int
    labels_after: int
