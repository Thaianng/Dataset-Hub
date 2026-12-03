"""Validated contracts for image inspection, saved revisions and review status."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from storage_api.models import Sha256Hex


class WorkspaceSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    hashes: Annotated[list[Sha256Hex], Field(min_length=1, max_length=60)]
    version: str | None


class ImageSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str | None
    revision: UUID | None
    history_cursor: str | None


class ImageRevision(BaseModel):
    model_config = ConfigDict(frozen=True)
    annotation_set_id: UUID
    task: str
    source_system: str
    created_by: str
    created_at: datetime
    review_status: str


class ImageLabels(ImageRevision):
    annotation_format: str
    label: JsonValue
    # {label name: [attribute definition]} recorded when the annotation set was stored.
    attribute_definitions: dict[str, JsonValue] | None = None
    # Orientation correction of the image these labels were drawn on (CVAT checkpoints record it).
    image_orientation: int = 1


class ImageSummary(BaseModel):
    content_sha256: Sha256Hex
    label_count: int | None
    status: Literal["unlabeled", "labeled"]


class ImageEditTarget(BaseModel):
    task: str
    task_id: int
    job_id: int
    frame: int
    url: str


class ImageWorkspace(BaseModel):
    labels: list[ImageLabels]
    history: list[ImageRevision]
    history_cursor: str | None
    edit_targets: list[ImageEditTarget]
    can_edit: bool
