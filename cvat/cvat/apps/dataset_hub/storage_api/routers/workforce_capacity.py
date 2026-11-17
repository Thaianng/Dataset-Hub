"""Account-level capacity controls over the same native allocation locks and jobs."""

from uuid import UUID

from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel, ConfigDict, Field

from cvat.apps.dataset_hub.workforce_capacity import active_annotation_jobs, capacity_transaction
from storage_api.db import workforce_planning as store
from storage_api.deps import context, current_user
from storage_api.errors import ConflictError
from storage_api.routers.workforce import require_hub_admin
from storage_api.routers.workforce_planning import apply_saved_capacity
from storage_api.workforce_planning import CapacityActivation, QuotaDraft

router = APIRouter(route_class=NativeDatabaseRoute, prefix="/v1/admin/workforce")


class AnnotatorCapacityDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    max_active_images: int | None = Field(ge=0, le=10000000)


class AnnotatorCapacity(AnnotatorCapacityDraft):
    user_id: UUID
    cvat_id: int
    name: str
    annotator_only: bool
    active_jobs: int
    active_images: int
    unopened_images: int
    review_images: int
    edited_images: int
    confirmed_images: int
    untouched_images: int
    unknown_images: int


class WorkforceCapacity(BaseModel):
    quota: QuotaDraft | None
    capacity_revision: int
    active_max_jobs: int | None
    active_rejection_limit: int | None
    items: list[AnnotatorCapacity]


@router.get("/capacity", response_model=WorkforceCapacity)
def capacity(request: Request) -> WorkforceCapacity:
    from cvat.apps.engine.models import HubAnnotatorCapacity, HubWorkforceLimit, Job

    require_hub_admin(request)
    with context(request).database.comparison_connection() as connection:
        people = store.people(connection)
        quota = store.quota(connection)
    active_users = set(get_user_model().objects.filter(pk__in=[person.cvat_id for person in people],
        is_active=True).values_list("pk", flat=True))
    people = [person for person in people if person.cvat_id in active_users]
    limits = HubAnnotatorCapacity.objects.in_bulk(active_users)
    jobs = (Job.objects.filter(type="annotation", assignee_id__in=active_users,
        segment__task_id__in=context(request).database.all_cvat_task_ids())
        .exclude(stage="acceptance", state="completed").select_related("segment__task__data", "hubjobprogress")
        .annotate(edited_frames=Count("hubframeprogress", filter=Q(hubframeprogress__edited_at__isnull=False)),
            confirmed_frames=Count("hubframeprogress", filter=Q(hubframeprogress__edited_at__isnull=True,
                hubframeprogress__confirmed_at__isnull=False))))
    loads: dict[int, list[int]] = {person.cvat_id: [0, 0, 0, 0, 0, 0, 0, 0] for person in people}
    for job in jobs.iterator(chunk_size=500):
        count, images, unopened, review, edited, confirmed, untouched_images, unknown = loads[job.assignee_id]
        frames = job.segment.frame_count
        if (job.stage == "annotation" and job.state != "completed") or job.state == "rejected":
            untouched = job.stage == "annotation" and job.state == "new" and job.hub_started_at is None
            coverage = getattr(job, "hubjobprogress", None)
            known = coverage.complete if coverage is not None else untouched
            remaining = frames - job.edited_frames - job.confirmed_frames
            loads[job.assignee_id] = [count + 1, images + frames, unopened + (frames if untouched else 0), review,
                edited + job.edited_frames, confirmed + job.confirmed_frames,
                untouched_images + (remaining if known else 0), unknown + (0 if known else remaining)]
        else:
            loads[job.assignee_id] = [count, images, unopened, review + frames, edited, confirmed, untouched_images, unknown]
    limit = HubWorkforceLimit.objects.filter(pk=1).first()
    return WorkforceCapacity(quota=quota, capacity_revision=limit.revision if limit else 0,
        active_max_jobs=limit.max_active_jobs if limit else None,
        active_rejection_limit=limit.max_rejections_per_unit if limit else None,
        items=[AnnotatorCapacity(user_id=person.id, cvat_id=person.cvat_id, name=person.name,
            annotator_only=person.annotator_only,
            revision=limits[person.cvat_id].revision if person.cvat_id in limits else 0,
            max_active_images=limits[person.cvat_id].max_active_images if person.cvat_id in limits else None,
            active_jobs=loads[person.cvat_id][0], active_images=loads[person.cvat_id][1],
            unopened_images=loads[person.cvat_id][2], review_images=loads[person.cvat_id][3],
            edited_images=loads[person.cvat_id][4], confirmed_images=loads[person.cvat_id][5],
            untouched_images=loads[person.cvat_id][6], unknown_images=loads[person.cvat_id][7]) for person in people])


@router.put("/quota", response_model=QuotaDraft)
def save_quota(body: QuotaDraft, request: Request) -> QuotaDraft:
    require_hub_admin(request)
    try:
        with capacity_transaction(), context(request).database.comparison_connection() as connection:
            return store.save_quota(connection, body, current_user(request).user_id)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error


@router.post("/capacity", response_model=WorkforceCapacity)
def activate_capacity(body: CapacityActivation, request: Request) -> WorkforceCapacity:
    require_hub_admin(request)
    apply_saved_capacity(body, request)
    return capacity(request)


@router.put("/annotators/{user_id}/capacity", response_model=AnnotatorCapacityDraft)
def save_annotator_capacity(user_id: UUID, body: AnnotatorCapacityDraft, request: Request) -> AnnotatorCapacityDraft:
    from cvat.apps.engine.models import HubAnnotatorCapacity, HubWorkforceLimit, Job

    require_hub_admin(request)
    with capacity_transaction():
        if not HubWorkforceLimit.objects.exists():
            raise HTTPException(409, "Áp dụng quota chung trước khi cấu hình giới hạn ảnh theo người.")
        with context(request).database.comparison_connection() as connection:
            person = next((person for person in store.people(connection) if person.id == user_id), None)
        if person is None or not get_user_model().objects.filter(pk=person.cvat_id, is_active=True).exists():
            raise HTTPException(404, f"Active account linked to CVAT not found: user_id={user_id}")
        previous = HubAnnotatorCapacity.objects.filter(pk=person.cvat_id).first()
        if (previous.revision if previous else 0) != body.revision:
            raise HTTPException(409, "Quota của người này đã thay đổi. Làm mới bảng trước khi lưu.")
        jobs = Job.objects.filter(active_annotation_jobs(), type="annotation", assignee_id=person.cvat_id,
            segment__task_id__in=context(request).database.all_cvat_task_ids()).select_related("segment__task__data")
        images = sum(job.segment.frame_count for job in jobs)
        if body.max_active_images is not None and body.max_active_images < images:
            raise HTTPException(409, f"Đang giữ {images} ảnh/trang; không thể hạ quota xuống {body.max_active_images}. "
                "Chuyển giao hoặc gửi duyệt các job trước khi giảm quota.")
        saved = body.model_copy(update={"revision": body.revision + 1})
        HubAnnotatorCapacity.objects.update_or_create(user_id=person.cvat_id,
            defaults={"max_active_images": saved.max_active_images, "revision": saved.revision})
        context(request).database.record_audit(current_user(request).user_id, "workforce.image_capacity_applied", None,
            {"user_id": str(user_id), "max_active_images": saved.max_active_images, "revision": saved.revision})
        return saved
