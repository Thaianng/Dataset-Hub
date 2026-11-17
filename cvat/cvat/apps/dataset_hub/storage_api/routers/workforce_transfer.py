"""Manager-controlled transfer of untouched pages, sharing the allocator's locks."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel, ConfigDict, Field
from rest_framework.exceptions import APIException

from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction
from cvat.apps.dataset_hub.workforce_transfer import (
    TransferPreview, TransferResult, document_members, preview_transfer,
    unavailable_reason, movable_units, select_units, available_images, move_frames,
)
from storage_api.deps import context, current_user
from storage_api.routers.workforce import dataset_jobs
from storage_api.routers.workforce_planning import require_manager

router = APIRouter(route_class=NativeDatabaseRoute, prefix="/v1/datasets/{dataset_id}/workforce/jobs/{job_id}/transfer")


class TransferDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    assignee_id: int = Field(gt=0)


@router.get("", response_model=TransferPreview)
def preview(dataset_id: UUID, job_id: int, request: Request) -> TransferPreview:
    require_manager(dataset_id, request)
    try:
        with capacity_transaction():
            job = dataset_jobs(dataset_id, request).filter(pk=job_id).select_related("segment__task__data").first()
            if job is None:
                raise HTTPException(404, "Job không thuộc dataset này.")
            return preview_transfer(job, document_members(context(request).database, dataset_id))
    except APIException as error:
        raise HTTPException(error.status_code, str(error.detail)) from error


@router.post("", response_model=TransferResult)
def transfer(dataset_id: UUID, job_id: int, body: TransferDraft, request: Request) -> TransferResult:
    from cvat.apps.engine.models import Task

    require_manager(dataset_id, request)
    database = context(request).database
    lock = database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(409, "Dataset đang đồng bộ hoặc tạo phiên bản. Thử chuyển giao lại sau khi hoàn tất.")
    try:
        if database.cvat_assignment_deletion(dataset_id) is not None or database.working_state(dataset_id).reverting_to is not None:
            raise HTTPException(409, "Hoàn tất xóa phân công hoặc khôi phục dataset trước khi chuyển giao.")
        with capacity_transaction():
            job = dataset_jobs(dataset_id, request).filter(pk=job_id).select_related("segment__task__data").first()
            if job is None:
                raise HTTPException(404, "Job không thuộc dataset này.")
            Task.objects.select_for_update().get(pk=job.segment.task_id)
            if job.hub_assignment_revision != body.revision:
                raise HTTPException(409, "Phân công đã thay đổi; mở lại phần chuyển giao.")
            reason = unavailable_reason(job)
            if reason is not None:
                raise HTTPException(409, reason)
            selected = select_units(movable_units(job, document_members(database, dataset_id)),
                available_images(database, body.assignee_id, job))
            if not selected:
                raise HTTPException(409, "Không có ảnh/tài liệu chưa làm phù hợp với quota của người nhận.")
            result = move_frames(job, body.assignee_id, selected, dataset_id)
        database.record_audit(current_user(request).user_id, "workforce.untouched_transferred", dataset_id,
            {"source_job_id": job_id, "target_job_id": result.job_id, "assignee_id": body.assignee_id, "images": result.images})
        return result
    except APIException as error:
        raise HTTPException(error.status_code, str(error.detail)) from error
    finally:
        database.release_dataset_version_lock(lock, dataset_id)
