"""Contracts for owner-reviewed archive contents."""

from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class ArchiveReview(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    review_id: UUID
    source_id: UUID
    item_index: int
    dataset_id: UUID
    archive_key: str
    filename: str
    status: Literal['queued', 'extracting', 'review', 'importing', 'done', 'failed']
    phase: Literal['extract', 'import']
    error: str | None
    total_files: int | None
    duplicate_files: int
    created_by: str
    task: str
    label_format: Literal['coco', 'custom', 'yolo']


class ArchiveEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    path: str
    landing_key: str
    size_bytes: int
    role: Literal['data', 'label', 'ignore']
    content_sha256: str | None


class ReviewSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paths: list[str] = Field(max_length=500)
    directory: str | None
    role: Literal['data', 'label', 'ignore']


class ReviewImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str
    label_format: Literal['auto', 'coco', 'custom', 'yolo']


class ReviewLanding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    landing_key: str
    filename: str
