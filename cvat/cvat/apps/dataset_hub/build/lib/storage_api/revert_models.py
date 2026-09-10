"""Contracts for restoring the mutable workspace without deleting releases."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class WorkingState(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    base_version: str | None
    reverting_to: str | None
    generation: int


class RevertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expected_generation: int = Field(ge=0)
    confirm_version: str


class RevertMember(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    alias_id: UUID
    content_sha256: bytes
    source_system: str
    original_name: str
    original_path: str | None
    attrs_json: str
    split: str
    ingested_at: datetime
    annotation_set_ids: list[UUID]


class RevertLabel(BaseModel):
    annotation_set_id: UUID
    review_status: str
    metadata: dict[str, JsonValue]
