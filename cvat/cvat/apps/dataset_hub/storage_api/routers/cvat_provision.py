"""Durable full-dataset provisioning using the existing batch and allocation paths."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from storage_api.deps import actor_name, context, current_user, require_owner
from storage_api.routers.cvat import ProvisionCVATRequest
from storage_api.routers.workforce_planning import apply_allocation, settings
from storage_api.workforce_planning import AllocationApply

router = APIRouter(prefix="/v1/datasets/{dataset_id}/cvat/provision-all")


class ProvisionStatus(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    state: Literal["queued", "completed", "failed"]
    error: str | None


@router.get("", response_model=ProvisionStatus | None)
def status(dataset_id: UUID, request: Request) -> ProvisionStatus | None:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    with storage.database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT state,error FROM cvat_provision_runs WHERE dataset_id=%s", (dataset_id,)).fetchone()
    return ProvisionStatus.model_validate(row) if row else None


@router.post("", response_model=ProvisionStatus, status_code=202)
def enqueue(dataset_id: UUID, body: ProvisionCVATRequest, request: Request) -> ProvisionStatus:
    storage = context(request)
    dataset = require_owner(storage, request, dataset_id, min_role="viewer")
    planning = settings(dataset_id, request)
    if body.task not in {"object-detection", "zero-shot-object-detection", "image-segmentation"}:
        raise HTTPException(422, f"Unsupported annotation task: {body.task}")
    if planning.team is None or planning.quota is None:
        raise HTTPException(409, "Hãy lưu đội ngũ và kích hoạt quota trước khi tạo toàn bộ job.")
    user = current_user(request)
    native_id = storage.database.cvat_user_id(user.user_id)
    if native_id is None:
        raise HTTPException(409, "Tài khoản chưa được liên kết với CVAT.")
    # Reuse the allocation endpoint's membership, capacity and revision validation.
    apply_allocation(dataset_id, AllocationApply(
        team_revision=planning.team.revision, quota_revision=planning.quota.revision), request)
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(409, "Dataset đang đồng bộ hoặc tạo phiên bản. Vui lòng thử lại.")
    try:
        if storage.database.cvat_assignment_deletion(dataset_id) is not None:
            raise HTTPException(409, "Hoàn tất xóa phân công trước khi tạo job.")
        from storage_api.cvat_projects import ensure_project
        from storage_api.cvat_client import CVATError
        try:
            ensure_project(storage, dataset_id, dataset["slug"], body.labels)
        except CVATError as error:
            raise HTTPException(502, str(error)) from error
        with storage.database.comparison_connection() as connection:
            existing = connection.execute("SELECT state,configuration FROM cvat_provision_runs WHERE dataset_id=%s", (dataset_id,)).fetchone()
            if existing and existing[0] == "queued":
                if ProvisionCVATRequest.model_validate(existing[1]) != body:
                    raise HTTPException(409, "Một đợt tạo job với cấu hình khác đang chạy.")
            else:
                connection.execute("""INSERT INTO cvat_provision_runs(dataset_id,configuration,cvat_user_id,actor,state,error)
                    VALUES(%s,%s,%s,%s,'queued',NULL) ON CONFLICT(dataset_id) DO UPDATE
                    SET configuration=EXCLUDED.configuration,cvat_user_id=EXCLUDED.cvat_user_id,
                    actor=EXCLUDED.actor,state='queued',error=NULL,updated_at=now()""",
                    (dataset_id, Jsonb(body.model_dump()), native_id, actor_name(request)))
        return ProvisionStatus(state="queued", error=None)
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)
