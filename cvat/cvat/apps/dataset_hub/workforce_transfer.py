"""Move untouched image units using native specific-frame segments, without copying media."""

from collections import defaultdict
from typing import TYPE_CHECKING
from uuid import UUID

from django.utils import timezone
from django.db import transaction
from django.conf import settings
from pydantic import BaseModel

from cvat.apps.dataset_hub.job_frames import relative_frames
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, active_annotation_jobs, image_capacities
from cvat.apps.engine import models
from storage_api.cvat_annotations import frame_hash
from storage_api.db.cvat import DOCUMENT_KEY

if TYPE_CHECKING:
    from storage_api.database import DatabaseConnector


class TransferPreview(BaseModel):
    revision: int
    total_images: int
    movable_images: int
    movable_units: int
    protected_images: int
    reason: str | None


class TransferResult(BaseModel):
    job_id: int
    images: int
    remaining_images: int


def document_members(database: "DatabaseConnector", dataset_id: UUID) -> dict[str, frozenset[str]]:
    with database.comparison_connection() as connection:
        rows = connection.execute(f"""SELECT DISTINCT encode(a.content_sha256,'hex'), {DOCUMENT_KEY}
            FROM image_aliases a WHERE a.dataset_id=%s AND a.superseded_by IS NULL AND a.discarded_at IS NULL""",
            (dataset_id,)).fetchall()
    groups: dict[str, set[str]] = defaultdict(set)
    identities: dict[str, str] = {}
    for digest, document in rows:
        unit = document or f"image:{digest}"
        if digest in identities and identities[digest] != unit:
            raise CapacityConflict(f"Image {digest} belongs to multiple documents; reconcile its document metadata before transferring")
        identities[digest] = unit
        groups[unit].add(digest)
    members = {unit: frozenset(hashes) for unit, hashes in groups.items()}
    return {digest: members[unit] for digest, unit in identities.items()}


def unavailable_reason(job: models.Job) -> str | None:
    if job.hub_retired or job.hub_group_id is not None:
        return "Job nhóm đối tác cần chia lại từ cổng đối tác."
    if job.stage != "annotation" or job.state not in {"new", "in progress"}:
        return "Job đang duyệt hoặc cần sửa phải được chuyển giao nguyên job."
    task = job.segment.task
    if task.mode != "annotation" or task.dimension != "2d" or task.overlap or task.consensus_replicas or task.data.validation_mode is not None:
        return "Chỉ tách job ảnh thông thường; job video, consensus hoặc kiểm định cần chuyển nguyên job."
    if task.data.storage_method != models.StorageMethodChoice.CACHE:
        return "Job dùng chunk tĩnh cần chuyển nguyên job; chỉ tách ảnh dùng bộ nhớ đệm CVAT."
    if job.labeledtrack_set.exists() or job.labeledinterval_set.exists():
        return "Job có track hoặc interval cần được chuyển nguyên job."
    if models.Job.objects.filter(segment__task=task).count() >= settings.MAX_JOBS_PER_TASK:
        return "Task đã chạm giới hạn số job của CVAT; chuyển giao nguyên job thay vì tách thêm."
    coverage = models.HubJobProgress.objects.filter(job=job).first()
    if not (coverage.complete if coverage else job.hub_started_at is None and job.state == "new"):
        return "Job chưa có tracking đầy đủ; chuyển nguyên job để bảo vệ công việc đã làm."
    return None


def movable_units(job: models.Job, documents: dict[str, frozenset[str]]) -> list[list[int]]:
    frames = relative_frames(job)
    data = job.segment.task.data
    images = {frame_hash(image.path): (image.frame - data.start_frame) // data.get_frame_step()
        for image in data.images.filter(frame__in=job.segment.frame_set)}
    if len(images) != len(frames):
        raise CapacityConflict(f"Cannot resolve a unique image for every frame in job {job.pk}")
    protected = set(models.HubFrameProgress.objects.filter(job=job).values_list("frame", flat=True))
    protected.update(job.issues.values_list("frame", flat=True))
    protected.update(data.deleted_frames)
    units: list[list[int]] = []
    visited: set[str] = set()
    for digest, frame in sorted(images.items(), key=lambda item: item[1]):
        if digest in visited:
            continue
        members = documents.get(digest)
        if members is None:
            continue
        visited.update(members)
        if not members.issubset(images):
            continue
        unit = sorted(images[member] for member in members)
        if not protected.intersection(unit):
            units.append(unit)
    return units


def preview_transfer(job: models.Job, documents: dict[str, frozenset[str]]) -> TransferPreview:
    reason = unavailable_reason(job)
    units = [] if reason else movable_units(job, documents)
    count = sum(map(len, units))
    return TransferPreview(revision=job.hub_assignment_revision, total_images=job.segment.frame_count,
        movable_images=count, movable_units=len(units), protected_images=job.segment.frame_count-count, reason=reason)


def available_images(database: "DatabaseConnector", target: int, source: models.Job) -> int:
    limit = models.HubWorkforceLimit.objects.filter(pk=1).first()
    if limit is None:
        raise CapacityConflict("Áp dụng quota chung trước khi chuyển phần chưa làm.")
    active = models.Job.objects.filter(active_annotation_jobs(), type="annotation", assignee_id=target,
        segment__task_id__in=database.all_cvat_task_ids()).exclude(pk=source.pk).select_related("segment__task__data")
    jobs = list(active)
    if len(jobs) >= limit.max_active_jobs:
        return 0
    maximum = image_capacities([target]).get(target)
    return source.segment.frame_count if maximum is None else max(0, maximum - sum(job.segment.frame_count for job in jobs))


def select_units(units: list[list[int]], capacity: int) -> set[int]:
    selected: set[int] = set()
    for unit in units:
        if len(selected) + len(unit) <= capacity:
            selected.update(unit)
    return selected


def move_frames(job: models.Job, target: int, selected: set[int], dataset_id: UUID) -> TransferResult:
    """Caller holds the dataset lock, capacity transaction and task row lock."""
    from cvat.apps.engine.serializers import JobWriteSerializer
    from cvat.apps.dataset_hub.workforce_review import team_for_job, eligible_annotators

    team = team_for_job(job)
    if team is None or target not in eligible_annotators(job, team) or target == job.assignee_id:
        raise CapacityConflict("Người nhận phải là annotator khác trong đội và chưa chạm ngưỡng reject của job.")
    remaining = relative_frames(job) - selected
    if not selected or not selected.issubset(relative_frames(job)):
        raise CapacityConflict("Không có ảnh hợp lệ để chuyển giao.")
    now = timezone.now()
    if remaining:
        data = job.segment.task.data
        segment = models.Segment.objects.create(task=job.segment.task, start_frame=min(selected), stop_frame=max(selected),
            type=models.SegmentType.SPECIFIC_FRAMES,
            frames=sorted(data.start_frame + frame * data.get_frame_step() for frame in selected), chunks_updated_date=now)
        destination = models.Job.objects.create(segment=segment, type="annotation", hub_assignment_revision=1)
        transaction.on_commit(destination.make_dirs)
        models.HubJobProgress.objects.create(job=destination, complete=True)
        for shape_model, attribute_model, relation in (
            (models.LabeledShape, models.LabeledShapeAttributeVal, "shape"),
            (models.LabeledImage, models.LabeledImageAttributeVal, "image"),
        ):
            identifiers = list(shape_model.objects.filter(job=job, frame__in=selected).values_list("pk", flat=True))
            attribute_model.objects.filter(job=job, **{f"{relation}_id__in": identifiers}).update(job=destination)
            shape_model.objects.filter(pk__in=identifiers).update(job=destination)
        job.hub_questions.filter(frame__in=selected).update(job=destination)
        models.HubRejectionCount.objects.bulk_create([
            models.HubRejectionCount(dataset_id=dataset_id, annotator_id=entry.annotator_id,
                unit_key=f"job:{destination.pk}", count=entry.count)
            for entry in models.HubRejectionCount.objects.filter(dataset_id=dataset_id, unit_key=f"job:{job.pk}")])
        previous_segment = job.segment
        job.segment = models.Segment.objects.create(task=previous_segment.task,
            start_frame=min(remaining), stop_frame=max(remaining), type=models.SegmentType.SPECIFIC_FRAMES,
            frames=sorted(data.start_frame + frame * data.get_frame_step() for frame in remaining))
        # A fresh segment identity prevents serving chunks prepared for the previous membership.
        job.save(update_fields=["segment"])
        previous_segment.delete()
    else:
        destination = job
    job.hub_assignment_revision += 1
    job.save(update_fields=["hub_assignment_revision", "updated_date"])
    serializer = JobWriteSerializer(destination, data={"assignee": target}, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    job.segment.task.touch()
    return TransferResult(job_id=destination.pk, images=len(selected), remaining_images=len(remaining))


def balance_new_people(database: "DatabaseConnector", dataset_id: UUID, added: set[int], task_ids: list[int]) -> int:
    """Rebalance saved-but-untouched units only when new team members arrive."""
    if not added:
        return 0
    sources = list(models.Job.objects.filter(segment__task_id__in=task_ids, type="annotation",
        stage="annotation", state__in=["new", "in progress"], assignee_id__isnull=False,
        hub_started_at__isnull=False)
        .exclude(assignee_id__in=added).select_related("segment__task__data").order_by("id"))
    sources = [job for job in sources if unavailable_reason(job) is None]
    if not sources:
        return 0
    documents = document_members(database, dataset_id)
    moved = 0
    for job in sources:
        models.Task.objects.select_for_update().get(pk=job.segment.task_id)
        for target in sorted(added):
            job.refresh_from_db()
            source_load = sum(item.segment.frame_count for item in models.Job.objects.filter(active_annotation_jobs(),
                type="annotation", segment__task_id__in=task_ids, assignee_id=job.assignee_id).select_related("segment__task__data"))
            target_load = sum(item.segment.frame_count for item in models.Job.objects.filter(active_annotation_jobs(),
                type="annotation", segment__task_id__in=task_ids, assignee_id=target).select_related("segment__task__data"))
            budget = min(max(0, (source_load-target_load)//2), available_images(database, target, job))
            from cvat.apps.dataset_hub.workforce_review import team_for_job, eligible_annotators
            team = team_for_job(job)
            if not budget or team is None or target not in eligible_annotators(job, team):
                continue
            selected = select_units(movable_units(job, documents), budget)
            if selected:
                result = move_frames(job, target, selected, dataset_id)
                moved += 1
                if not result.remaining_images:
                    break
    return moved
