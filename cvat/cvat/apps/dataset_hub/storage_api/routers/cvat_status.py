"""Read current synchronization progress without triggering annotation writes."""

from dataclasses import asdict
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from storage_api.cvat_client import CVATError, configured_cvat
from storage_api.cvat_sync import native_task_revision
from storage_api.db.cvat import CVATTaskRow
from storage_api.deps import actor_name, context, current_user, require_owner
from storage_api.cvat_annotations import CVATAnnotationError, frame_hash
from storage_api.models import AliasItem
from storage_api.cvat_annotations import CVATShape, CVATTag, coco_to_annotations
from storage_api.cvat_attributes import specs_by_name
from storage_api.cvat_revert import prepare_tasks
from storage_api.cvat_content import content_attributes, named_fields
from storage_api.routers.asset_workspace import image_workspace
from storage_api.workspace_models import ImageSelection

router = APIRouter(route_class=NativeDatabaseRoute)


class ProjectLabelSettings(BaseModel):
    dataset_id: UUID
    task_categories: list[str]
    can_edit: bool


@router.get("/v1/cvat/projects/{project_id}/label-settings", response_model=ProjectLabelSettings | None)
def project_label_settings(project_id: int, request: Request) -> ProjectLabelSettings | None:
    """Expose dataset task choices without granting native label write permissions."""
    storage = context(request)
    dataset_id = storage.database.cvat_project_dataset(project_id)
    if dataset_id is None:
        return None
    row = require_owner(storage, request, dataset_id, min_role="viewer")
    user = current_user(request)
    dataset = storage.database.dataset(dataset_id)
    if dataset is None:
        raise HTTPException(404, f"Dataset linked to CVAT project {project_id} does not exist: dataset_id={dataset_id}")
    can_edit = user is not None and (user.is_admin or row["owner_id"] == user.user_id
        or storage.database.dataset_member_role(dataset_id, user.user_id) == "editor")
    return ProjectLabelSettings(dataset_id=dataset_id, task_categories=dataset["task_categories"], can_edit=can_edit)


class ObjectPreparation(BaseModel):
    migrated: int = Field(ge=0)
    task_categories: list[str]


@router.post("/v1/cvat/jobs/{job_id}/objects", response_model=ObjectPreparation)
def prepare_objects(job_id: int, request: Request) -> ObjectPreparation:
    """Prepare named labels before the client loads the job's label definitions."""
    from cvat.apps.engine import models
    from storage_api.cvat_object_migration import migrate_job_fields, needs_field_migration
    storage = context(request)
    job = models.Job.objects.select_related("segment__task").filter(pk=job_id).first()
    if job is None or job.hub_retired:
        raise HTTPException(404, f"CVAT job {job_id} does not exist")
    user = current_user(request)
    if user is None:
        raise HTTPException(403, "An authenticated Hub account is required")
    native_id = storage.database.cvat_user_id(user.user_id)
    from cvat.apps.dataset_hub.partner_scope import require_partner_task
    from cvat.apps.dataset_hub.workforce_review import team_for_job
    from rest_framework.exceptions import PermissionDenied
    if native_id is not None:
        try:
            require_partner_task(native_id, job.segment.task_id)
        except PermissionDenied as error:
            raise HTTPException(403, str(error)) from error
    team = team_for_job(job)
    reviewer = team is not None and native_id in team.reviewers
    if storage.database.is_annotator(user.user_id) and (native_id is None or (job.assignee_id != native_id and not reviewer)):
        raise HTTPException(403, f"Only the assigned annotator can prepare CVAT objects: job_id={job_id}")
    dataset_id = storage.database.cvat_task_dataset(job.segment.task_id)
    if dataset_id is None:
        return ObjectPreparation(migrated=0, task_categories=[])
    if native_id is None or (job.assignee_id != native_id and not reviewer):
        require_owner(storage, request, dataset_id, min_role="viewer")
    dataset = storage.database.dataset(dataset_id)
    if dataset is None:
        raise HTTPException(404, f"Dataset linked to CVAT job {job_id} does not exist: dataset_id={dataset_id}")
    if not needs_field_migration(job_id):
        return ObjectPreparation(migrated=0, task_categories=dataset["task_categories"])
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(409, "Dataset đang được cập nhật. Mở lại job sau khi đồng bộ hoàn tất.")
    try:
        if storage.database.working_state(dataset_id).reverting_to is not None:
            raise HTTPException(409, "Hoàn tất thao tác cập nhật dataset trước khi mở job.")
        return ObjectPreparation(migrated=migrate_job_fields(storage, dataset_id, job_id, actor_name(request)),
            task_categories=dataset["task_categories"])
    except (CVATAnnotationError, ValidationError) as error:
        raise HTTPException(422, str(error)) from error
    except CVATError as error:
        raise HTTPException(502, str(error)) from error
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)


class HistoryShapes(BaseModel):
    frame: int
    shapes: list[CVATShape]
    tags: list[CVATTag]


@router.get("/v1/cvat/tasks/{task_id}/history-shapes", response_model=HistoryShapes, response_model_exclude_none=True)
def history_shapes(task_id: int, name: str, revision: UUID, request: Request) -> HistoryShapes:
    """Convert an immutable image revision for local editing without writing to CVAT."""
    item = history_image(task_id, name, request)
    if item is None:
        raise HTTPException(404, "CVAT task is not linked to Dataset Hub")
    storage = context(request)
    require_owner(storage, request, item.dataset_id, min_role="editor")
    rows = [row for row in storage.database.cvat_tasks(item.dataset_id) if row.task_id == task_id]
    workspace = image_workspace(item.dataset_id, item.content_sha256,
        ImageSelection(version=None, revision=revision, history_cursor=None), request)
    try:
        plan = prepare_tasks(rows, {item.content_sha256: workspace.labels})[0]
        labels = configured_cvat().labels(task_id)
        converted = coco_to_annotations(plan.documents, {item.content_sha256: item.content_sha256}, plan.frames,
            {label.name: label.id for label in labels}, rows[0].task, content_attributes(labels), named_fields(labels),
            specs_by_name(labels))
        frames = [index for index, frame in enumerate(plan.frames) if frame_hash(frame.name) == item.content_sha256]
        if len(frames) != 1:
            raise HTTPException(409, "Cannot locate a unique frame for this image")
        return HistoryShapes(frame=frames[0], shapes=converted.shapes, tags=converted.tags)
    except CVATAnnotationError as error:
        raise HTTPException(422, str(error)) from error
    except CVATError as error:
        raise HTTPException(502, str(error)) from error


@router.get("/v1/cvat/tasks/{task_id}/history-image", response_model=AliasItem | None)
def history_image(task_id: int, name: str, request: Request) -> AliasItem | None:
    """Resolve a task-owned image for the existing read-only revision viewer."""
    storage = context(request)
    dataset_id = storage.database.cvat_task_dataset(task_id)
    if dataset_id is None:
        return None
    require_owner(storage, request, dataset_id, min_role="viewer")
    try:
        digest = bytes.fromhex(frame_hash(name))
    except CVATAnnotationError as error:
        raise HTTPException(422, str(error)) from error
    if digest not in storage.database.cvat_task_assets(task_id):
        raise HTTPException(404, "Image does not belong to this CVAT task")
    rows = storage.database.aliases_by_content(dataset_id, [digest])
    if not rows:
        raise HTTPException(404, "The Hub image linked to this CVAT task was not found")
    row = rows[0]
    return AliasItem(**asdict(row), url=storage.s3.presign_preview_get(row.s3_bucket, row.s3_key))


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
    engagement_id: int | None
    released_version: str | None
    release_error: str | None


def status(row: CVATTaskRow) -> SyncStatus:
    """Read from the CVAT tables of this process: every open annotation page polls this, so no self-HTTP."""
    from cvat.apps.engine.models import Job, Task
    try:
        revision = native_task_revision(row.task_id)
    except Task.DoesNotExist:
        return SyncStatus(task_id=row.task_id, state="error", error=f"CVAT task {row.task_id} not found",
            approved_jobs=0, total_jobs=0)
    jobs = Job.objects.filter(segment__task_id=row.task_id, type="annotation", hub_retired=False)
    state = "error" if row.sync_error else "synced" if row.sync_revision == revision else "pending"
    return SyncStatus(task_id=row.task_id, state=state, error=row.sync_error,
        approved_jobs=jobs.filter(stage="acceptance", state="completed").count(), total_jobs=jobs.count())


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
    from cvat.apps.engine.models import HubDatasetEngagement
    engagement = HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).first()
    return ReviewSummary(managed=bool(rows), total_images=total, reviewed_images=reviewed,
        pending_images=total-reviewed, tasks=[status(row) for row in rows if row.ready],
        engagement_id=engagement.pk if engagement else None, released_version=engagement.released_version if engagement else None,
        release_error=engagement.release_error if engagement else None)


@router.post("/v1/cvat/tasks/{task_id}/document-labels")
def enable_document_labels(task_id: int, request: Request) -> dict[str, bool]:
    """Owners explicitly enable KIE/QA on an existing managed project without replacing data."""
    from storage_api.cvat_content import ensure_content_attributes
    from storage_api.cvat_projects import ensure_provision_project
    from storage_api.routers.workforce_planning import require_manager
    storage = context(request)
    dataset_id = storage.database.cvat_task_dataset(task_id)
    if dataset_id is None:
        raise HTTPException(404, f"Task {task_id} is not linked to Dataset Hub")
    require_manager(dataset_id, request)
    dataset = require_owner(storage, request, dataset_id)
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(409, "Dataset đang được cập nhật. Thử bật KIE/QA sau khi hoàn tất.")
    try:
        ensure_provision_project(storage, dataset_id, dataset["slug"], ["KIE", "QA"])
        ensure_content_attributes(task_id, {"KIE", "QA"})
        return {"enabled": True}
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)
