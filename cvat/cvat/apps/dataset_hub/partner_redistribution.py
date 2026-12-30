"""Plan and atomically redistribute unfinished frames within native image tasks."""

from collections import defaultdict
from hashlib import sha256
import json
from uuid import UUID

from django.conf import settings
from django.db import transaction
from pydantic import BaseModel, Field
from rest_framework.exceptions import ValidationError

from cvat.apps.dataset_hub.frame_review import annotation_fingerprints
from cvat.apps.dataset_hub.job_frames import relative_frames
from cvat.apps.dataset_hub.partner_groups import annotator_group, require_job_manager, require_target_manager
from cvat.apps.dataset_hub.partner_views import engagement_jobs
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, active_annotation_jobs, image_capacities
from cvat.apps.dataset_hub.workforce_review import eligible_annotators, team_for_job
from cvat.apps.dataset_hub.workforce_transfer import document_members
from cvat.apps.engine import models
from storage_api.app import app as hub_application
from storage_api.cvat_annotations import frame_hash


class Allocation(BaseModel):
    task_id: int
    user_id: int
    group_id: int | None
    sources: dict[int, list[int]]
    images: int


class SkippedJob(BaseModel):
    job_id: int
    images: int
    reason: str


class RedistributionPlan(BaseModel):
    signature: str
    images: int
    protected_images: int
    allocations: list[Allocation]
    skipped: list[SkippedJob]
    conflicts: list[str]


class RedistributionDraft(BaseModel):
    job_ids: list[int] = Field(min_length=1, max_length=200)
    user_ids: list[int] = Field(min_length=1, max_length=100)
    images_per_job: int = Field(ge=1, le=10000)


def task_constraint(job: models.Job) -> str | None:
    task = job.segment.task
    if job.stage != "annotation" or job.state == "completed":
        return "Đang chờ review hoặc nghiệm thu; trả job về sửa trước khi chia lại."
    if task.mode != "annotation" or task.dimension != "2d" or task.overlap or task.consensus_replicas or task.data.validation_mode is not None:
        return "Chỉ chia lại task ảnh 2D không overlap, consensus hoặc kiểm định."
    if task.data.storage_method != models.StorageMethodChoice.CACHE:
        return "Task dùng chunk tĩnh; cần chuyển người phụ trách nguyên job."
    if job.labeledtrack_set.exists() or job.labeledinterval_set.exists():
        return "Job có track/interval; cần chuyển người phụ trách nguyên job."
    return None


def transferable_units(job: models.Job, documents: dict[str, frozenset[str]], fingerprints: dict[int, str]) -> list[list[int]]:
    protected = {row.frame for row in models.HubFrameReview.objects.filter(job=job, decision="accepted")
        if fingerprints.get(row.frame) == row.fingerprint}
    protected.update(job.segment.task.data.deleted_frames)
    data = job.segment.task.data
    images = {frame_hash(image.path): (image.frame-data.start_frame)//data.get_frame_step()
        for image in data.images.filter(frame__in=job.segment.frame_set)}
    if len(images) != len(fingerprints):
        raise CapacityConflict(f"Job #{job.pk} does not have one unique image identity for every frame")
    units: list[list[int]] = []
    visited: set[str] = set()
    for digest, frame in sorted(images.items(), key=lambda item: item[1]):
        if digest in visited:
            continue
        members = documents.get(digest)
        if members is None:
            raise CapacityConflict(f"Job #{job.pk}, frame {frame}: image has no active dataset alias")
        visited.update(members)
        if not members.issubset(images):
            continue
        unit = sorted(images[member] for member in members)
        if not protected.intersection(unit):
            units.append(unit)
    return units


def plan_redistribution(engagement: models.HubDatasetEngagement, draft: RedistributionDraft, actor: int) -> RedistributionPlan:
    if len(set(draft.job_ids)) != len(draft.job_ids) or len(set(draft.user_ids)) != len(draft.user_ids):
        raise ValidationError("Choose distinct jobs and target annotators")
    database = hub_application.state.storage.database
    state = database.working_state(engagement.dataset_id)
    if state.reverting_to is not None or database.cvat_assignment_deletion(engagement.dataset_id) is not None:
        raise CapacityConflict("Dataset update or assignment deletion is pending; finish it before redistributing jobs")
    if engagement.closed_at is not None or engagement.released_version is not None:
        raise CapacityConflict("This engagement is closed or published; create a new engagement before redistributing")
    if database.active_prelabel_run_for_dataset(engagement.dataset_id) is not None:
        raise CapacityConflict("Prelabel is running for this dataset; finish it before redistributing")
    with database.comparison_connection() as db:
        provisioning = db.execute("SELECT state FROM cvat_provision_runs WHERE dataset_id=%s AND state='queued'", (engagement.dataset_id,)).fetchone()
    if provisioning:
        raise CapacityConflict("Job creation is queued for this dataset; finish it before redistributing")
    jobs = list(engagement_jobs(engagement).filter(pk__in=draft.job_ids).order_by("id"))
    if len(jobs) != len(draft.job_ids):
        raise ValidationError("Every source job must belong to this active engagement and must not be retired")
    source_frames: dict[int, set[int]] = defaultdict(set)
    for job in jobs:
        source_frames[job.segment.task_id].update(relative_frames(job))
    siblings = models.Job.objects.filter(type="annotation", hub_retired=False,
        segment__task_id__in=source_frames).exclude(pk__in=draft.job_ids).select_related("segment__task__data")
    for sibling in siblings:
        overlap = source_frames[sibling.segment.task_id] & relative_frames(sibling)
        if overlap:
            raise CapacityConflict(f"Task #{sibling.segment.task_id}: frame {min(overlap)} is also assigned to job #{sibling.pk}. Resolve overlapping frame assignments before redistributing")
    targets = set(models.HubPartnerMember.objects.filter(partner_id=engagement.partner_id, user_id__in=draft.user_ids,
        user__is_active=True).values_list("user_id", flat=True))
    if targets != set(draft.user_ids):
        raise ValidationError("All target annotators must be active members of this partner")
    for target in draft.user_ids:
        require_target_manager(engagement.partner_id, target, actor)
    documents = document_members(database, engagement.dataset_id)
    skipped: list[SkippedJob] = []
    allocations: list[Allocation] = []
    source_state: list[object] = []
    load = dict.fromkeys(draft.user_ids, 0)
    retired: set[int] = set()
    conflict: list[str] = []
    memberships = {target: annotator_group(engagement.partner_id, target) for target in draft.user_ids}
    seen: dict[int, set[int]] = defaultdict(set)
    for job in jobs:
        require_job_manager(job, actor)
        reason = task_constraint(job)
        fingerprints = annotation_fingerprints(job)
        source_state.append([job.pk, job.hub_assignment_revision, job.updated_date.isoformat(), job.stage, job.state,
            job.assignee_id, job.hub_group_id, sorted(relative_frames(job)), fingerprints,
            list(job.issues.order_by("id").values_list("id", "resolved", "updated_date")),
            list(models.HubFrameReview.objects.filter(job=job).order_by("frame").values_list("frame", "decision", "fingerprint", "reviewed_at"))])
        if reason:
            skipped.append(SkippedJob(job_id=job.pk, images=job.segment.frame_count, reason=reason))
            continue
        units = transferable_units(job, documents, fingerprints)
        moved = set(frame for unit in units for frame in unit)
        if seen[job.segment.task_id].intersection(relative_frames(job)):
            raise CapacityConflict(f"Task #{job.segment.task_id} has overlapping source jobs; resolve duplicate assignments first")
        seen[job.segment.task_id].update(relative_frames(job))
        if moved == relative_frames(job):
            retired.add(job.pk)
        if len(moved) < job.segment.frame_count:
            skipped.append(SkippedJob(job_id=job.pk, images=job.segment.frame_count-len(moved),
                reason="Giữ ảnh đã duyệt, ảnh đã xóa và tài liệu chưa đủ trang trong job."))
        team = team_for_job(job)
        allowed = set(eligible_annotators(job, team)) if team is not None else set()
        for unit in units:
            if len(unit) > draft.images_per_job:
                conflict.append(f"Job #{job.pk}: tài liệu {len(unit)} trang vượt mức {draft.images_per_job} ảnh/job")
                continue
            available = [target for target in draft.user_ids if target in allowed]
            if not available:
                conflict.append(f"Job #{job.pk}: người nhận đã chạm ngưỡng trả sửa hoặc không còn trong đội")
                continue
            target = min(available, key=lambda person: (load[person], draft.user_ids.index(person)))
            partition = next((entry for entry in reversed(allocations) if entry.task_id == job.segment.task_id
                and entry.user_id == target and entry.images + len(unit) <= draft.images_per_job), None)
            if partition is None:
                partition = Allocation(task_id=job.segment.task_id, user_id=target,
                    group_id=memberships[target], sources={}, images=0)
                allocations.append(partition)
            partition.sources.setdefault(job.pk, []).extend(unit)
            partition.images += len(unit)
            load[target] += len(unit)
    quotas = {quota.user_id: quota for quota in models.HubEngagementQuota.objects.filter(engagement=engagement)}
    current = list(engagement_jobs(engagement).filter(active_annotation_jobs()).select_related("segment__task__data"))
    capacity = image_capacities(draft.user_ids)
    for target in draft.user_ids:
        incoming = sum(entry.user_id == target for entry in allocations)
        existing = sum(job.assignee_id == target and job.pk not in retired for job in current)
        maximum = quotas[target].max_active_jobs if target in quotas else engagement.max_active_jobs
        if incoming + existing > maximum:
            conflict.append(f"Người #{target}: {existing} job đang giữ + {incoming} job mới vượt quota {maximum}")
        if target in capacity:
            active = models.Job.objects.filter(active_annotation_jobs(), assignee_id=target, type="annotation",
                segment__task_id__in=database.all_cvat_task_ids()).exclude(pk__in=retired).select_related("segment__task__data")
            released = sum(len(frames) for entry in allocations for source, frames in entry.sources.items()
                if next(job for job in jobs if job.pk == source).assignee_id == target and source not in retired)
            total = sum(job.segment.frame_count for job in active) - released + load[target]
            if total > capacity[target]:
                conflict.append(f"Người #{target}: {total} ảnh sau phân bổ vượt quota ảnh {capacity[target]}")
    for task_id in {entry.task_id for entry in allocations}:
        count = models.Job.objects.filter(segment__task_id=task_id).count()
        if count + sum(entry.task_id == task_id for entry in allocations) > settings.MAX_JOBS_PER_TASK:
            conflict.append(f"Task #{task_id} vượt giới hạn {settings.MAX_JOBS_PER_TASK} job CVAT")
    signature = sha256(json.dumps([draft.model_dump(), source_state, state.generation,
        [entry.model_dump() for entry in allocations], conflict, memberships,
        [(job.pk, job.assignee_id, job.stage, job.state) for job in current]], sort_keys=True, default=str).encode()).hexdigest()
    return RedistributionPlan(signature=signature, images=sum(entry.images for entry in allocations),
        protected_images=sum(entry.images for entry in skipped), allocations=allocations, skipped=skipped, conflicts=sorted(set(conflict)))


def specific_segment(task: models.Task, frames: set[int]) -> models.Segment:
    data = task.data
    return models.Segment.objects.create(task=task, start_frame=min(frames), stop_frame=max(frames),
        type=models.SegmentType.SPECIFIC_FRAMES,
        frames=sorted(data.start_frame + frame*data.get_frame_step() for frame in frames))


def move_saved_frames(source: models.Job, destination: models.Job, frames: set[int]) -> None:
    for shape_model, attribute_model, relation in (
        (models.LabeledShape, models.LabeledShapeAttributeVal, "shape"),
        (models.LabeledImage, models.LabeledImageAttributeVal, "image"),
    ):
        identifiers = list(shape_model.objects.filter(job=source, frame__in=frames).values_list("pk", flat=True))
        attribute_model.objects.filter(job=source, **{f"{relation}_id__in": identifiers}).update(job=destination)
        shape_model.objects.filter(pk__in=identifiers).update(job=destination)
    models.HubFrameProgress.objects.filter(job=source, frame__in=frames).update(job=destination)
    models.HubFrameReview.objects.filter(job=source, frame__in=frames).update(job=destination)
    source.issues.filter(frame__in=frames).update(job=destination)
    source.hub_questions.filter(frame__in=frames).update(job=destination)
    models.HubWorkNotification.objects.filter(job=source, frame__in=frames).update(job=destination)


def apply_redistribution(engagement: models.HubDatasetEngagement, plan: RedistributionPlan, operation_id: UUID,
    actor: int) -> dict[str, object]:
    if plan.conflicts:
        raise CapacityConflict("; ".join(plan.conflicts))
    if not plan.allocations:
        raise CapacityConflict("No rejected or unsubmitted images are available in the selected jobs")
    operation = models.HubRedistribution.objects.create(id=operation_id, engagement=engagement, actor_id=actor,
        signature=plan.signature, result={})
    sources = {job.pk: job for job in engagement_jobs(engagement).filter(
        pk__in={source for entry in plan.allocations for source in entry.sources})}
    moved: dict[int, set[int]] = defaultdict(set)
    destinations: list[dict[str, int]] = []
    for entry in plan.allocations:
        task = models.Task.objects.select_related("data").get(pk=entry.task_id)
        frames = {frame for values in entry.sources.values() for frame in values}
        destination = models.Job.objects.create(segment=specific_segment(task, frames), type="annotation",
            assignee_id=entry.user_id, hub_group_id=entry.group_id, hub_assignment_revision=1)
        transaction.on_commit(destination.make_dirs)
        from cvat.apps.dataset_hub.workforce_progress import initialize_progress
        complete = all(initialize_progress(sources[source_id]).complete for source_id in entry.sources)
        models.HubJobProgress.objects.create(job=destination, complete=complete)
        for source_id, selected in entry.sources.items():
            move_saved_frames(sources[source_id], destination, set(selected))
            models.HubFrameTransfer.objects.bulk_create([models.HubFrameTransfer(operation=operation,
                source_id=source_id, destination=destination, frame=frame) for frame in selected])
            moved[source_id].update(selected)
        from cvat.apps.dataset_hub.work_notifications import notify_job_change
        notify_job_change(destination, actor, None, "annotation", "new")
        destinations.append({"job_id": destination.pk, "task_id": task.pk, "user_id": entry.user_id, "images": len(frames)})
    for source_id, selected in moved.items():
        source = sources[source_id]
        remaining = relative_frames(source)-selected
        if remaining:
            old = source.segment
            source.segment = specific_segment(old.task, remaining)
            source.save(update_fields=["segment"])
            old.delete()
        else:
            source.hub_retired = True
        source.hub_assignment_revision += 1
        source.save(update_fields=["hub_retired", "hub_assignment_revision", "updated_date"])
        models.HubJobReview.objects.filter(job=source).delete()
        source.segment.task.touch()
    result = {"operation_id": str(operation_id), "images": plan.images, "jobs": destinations}
    operation.result = result
    operation.save(update_fields=["result"])
    return result
