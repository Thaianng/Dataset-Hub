"""Read current synchronization progress without triggering annotation writes."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from storage_api.cvat_client import CVATError, configured_cvat
from storage_api.cvat_sync import task_revision
from storage_api.db.cvat import CVATTaskRow
from storage_api.deps import context, require_owner

router = APIRouter()


class SyncStatus(BaseModel):
    model_config = ConfigDict(frozen=True)
    task_id: int
    state: Literal["pending", "synced", "error"]
    error: str | None
    approved_jobs: int
    total_jobs: int


class ReviewSummary(BaseModel):
    model_config = ConfigDict(frozen=True)
    managed: bool
    total_images: int
    reviewed_images: int
    pending_images: int
    tasks: list[SyncStatus]


def status(row: CVATTaskRow) -> SyncStatus:
    client = configured_cvat()
    try:
        task = client.task(row.task_id)
        jobs = client.jobs(row.task_id)
        state = "error" if row.sync_error else "synced" if row.sync_revision == task_revision(task, jobs) else "pending"
        return SyncStatus(task_id=row.task_id, state=state, error=row.sync_error,
            approved_jobs=sum(job.stage == "acceptance" and job.state == "completed" for job in jobs), total_jobs=len(jobs))
    except CVATError as error:
        return SyncStatus(task_id=row.task_id, state="error", error=str(error), approved_jobs=0, total_jobs=0)


@router.get("/v1/cvat/tasks/{task_id}/sync", response_model=SyncStatus | None)
def task_status(task_id: int, request: Request) -> SyncStatus | None:
    storage = context(request)
    dataset_id = storage.database.cvat_task_dataset(task_id)
    if dataset_id is None:
        return None
    require_owner(storage, request, dataset_id, min_role="viewer")
    rows = [row for row in storage.database.cvat_tasks(dataset_id) if row.task_id == task_id]
    return status(rows[0]) if rows else None


@router.get("/v1/datasets/{dataset_id}/cvat/review-summary", response_model=ReviewSummary)
def review_summary(dataset_id: UUID, request: Request) -> ReviewSummary:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    rows = storage.database.cvat_tasks(dataset_id)
    total, reviewed = storage.database.cvat_review_counts(dataset_id)
    return ReviewSummary(managed=bool(rows), total_images=total, reviewed_images=reviewed,
        pending_images=total-reviewed, tasks=[status(row) for row in rows if row.ready])
