"""Persist physical task replacements and the full image catalogue for later revert."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from storage_api.cvat_annotations import CVATFrame


class JobSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    native_id: int
    hashes: list[str]
    assignee_id: int | None


class TaskSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    project_id: int
    owner_id: int | None
    assignee_id: int | None
    organization_id: int | None
    bug_tracker: str | None
    subset: str
    catalogue: list[str]
    frames: list[CVATFrame]
    jobs: list[JobSnapshot]
    target_jobs: dict[int, int]


class TaskReplacement(BaseModel):
    model_config = ConfigDict(frozen=True)
    operation_key: str
    dataset_id: UUID
    source_task_id: int
    target_task_id: int | None
    request_id: str | None
    config: TaskSnapshot
    hashes: list[str]
    phase: Literal["planned", "active", "complete"]
