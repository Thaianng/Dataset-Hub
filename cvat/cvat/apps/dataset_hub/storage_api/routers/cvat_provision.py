"""Durable full-dataset provisioning using the existing batch and allocation paths."""

from typing import Literal
from storage_api.models import TaskName
from storage_api.task_contracts import CVAT_FORMATS
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from storage_api.deps import actor_name, context, current_user, require_owner, require_image_dataset
from storage_api.routers.workforce_planning import apply_allocation, settings
from storage_api.workforce_planning import AllocationApply
from storage_api.cvat_provision_labels import validate_label_names
from storage_api.cvat_annotations import CVATAnnotationError

router = APIRouter(route_class=NativeDatabaseRoute, prefix="/v1/datasets/{dataset_id}/cvat/provision-all")


class ProvisionStatus(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    state: Literal["queued", "completed", "failed"]
    error: str | None


class ProvisionAllRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task: TaskName
    labels: list[str]


class ProvisionRunConfig(ProvisionAllRequest):
    engagement_id: int | None = None
    target_jobs: int = Field(ge=1)
    initial_task_count: int = Field(ge=0)
    # None splits every pending image evenly over target_jobs (the original behaviour). A number fills each
    # new job with that many images and leaves the rest pending for a later run, e.g. a 100 x 10 trial batch.
    images_per_job: int | None = Field(default=None, ge=1, le=10000)


@router.get("", response_model=ProvisionStatus | None)
def status(dataset_id: UUID, request: Request) -> ProvisionStatus | None:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    with storage.database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT state,error FROM cvat_provision_runs WHERE dataset_id=%s", (dataset_id,)).fetchone()
    return ProvisionStatus.model_validate(row) if row else None


@router.post("", response_model=ProvisionStatus, status_code=202)
def enqueue(dataset_id: UUID, body: ProvisionAllRequest, request: Request) -> ProvisionStatus:
    storage = context(request)
    dataset = require_owner(storage, request, dataset_id, min_role="viewer")
    planning = settings(dataset_id, request)
    require_image_dataset(storage, dataset_id, "Giao việc gán nhãn CVAT")
    if body.task not in CVAT_FORMATS:
        raise HTTPException(422, f"Unsupported annotation task: {body.task}")
    if planning.team is None or planning.quota is None:
        raise HTTPException(409, "Hãy lưu đội ngũ và kích hoạt quota trước khi tạo toàn bộ job.")
    user = current_user(request)
    native_id = storage.database.cvat_user_id(user.user_id)
    if native_id is None:
        raise HTTPException(409, "Tài khoản chưa được liên kết với CVAT.")
    from storage_api.cvat_client import CVATError
    try:
        validate_label_names(storage, dataset_id, body.task, body.labels)
    except CVATAnnotationError as error:
        raise HTTPException(422, str(error)) from error
    except CVATError as error:
        raise HTTPException(502, str(error)) from error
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
        from storage_api.cvat_provision_labels import kie_field_names
        try:
            ensure_project(storage, dataset_id, dataset["slug"], body.labels, kie_field_names(body.task, body.labels))
        except CVATError as error:
            raise HTTPException(502, str(error)) from error
        with storage.database.comparison_connection() as connection:
            existing = connection.execute("SELECT state,configuration FROM cvat_provision_runs WHERE dataset_id=%s", (dataset_id,)).fetchone()
            if existing and existing[0] == "queued":
                running = ProvisionRunConfig.model_validate(existing[1])
                if running.task != body.task or running.labels != body.labels:
                    raise HTTPException(409, "Một đợt tạo job với cấu hình khác đang chạy.")
            else:
                current_count = len(storage.database.cvat_tasks(dataset_id))
                previous = ProvisionRunConfig.model_validate(existing[1]) if existing and existing[0] == "failed" else None
                configuration = previous if previous and previous.task == body.task and previous.labels == body.labels \
                    and current_count - previous.initial_task_count < previous.target_jobs else ProvisionRunConfig(
                        **body.model_dump(), target_jobs=len(planning.team.annotator_ids), initial_task_count=current_count)
                connection.execute("""INSERT INTO cvat_provision_runs(dataset_id,configuration,cvat_user_id,actor,state,error)
                    VALUES(%s,%s,%s,%s,'queued',NULL) ON CONFLICT(dataset_id) DO UPDATE
                    SET configuration=EXCLUDED.configuration,cvat_user_id=EXCLUDED.cvat_user_id,
                    actor=EXCLUDED.actor,state='queued',error=NULL,updated_at=now()""",
                    (dataset_id, Jsonb(configuration.model_dump()), native_id, actor_name(request)))
        return ProvisionStatus(state="queued", error=None)
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)
