"""Read-only capacity checks before a CLI sends image or annotation bytes."""
from collections import defaultdict
from pydantic import BaseModel, ConfigDict
from storage_api.deps import StorageContext
from storage_api.cvat_annotations import CVATDataMeta, frame_hash
from storage_api.cvat_client import configured_cvat
from uuid import UUID


class ReopeningJob(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    job_id: int
    assignee_id: int
    images: int


class CapacityLoad(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    assignee_id: int
    active_jobs: int
    active_images: int
    max_jobs: int
    max_images: int | None


def capacity_conflicts(jobs: list[ReopeningJob], loads: list[CapacityLoad]) -> list[str]:
    errors: list[str] = []
    for load in loads:
        incoming = [job for job in jobs if job.assignee_id == load.assignee_id]
        count = load.active_jobs + len(incoming)
        images = load.active_images + sum(job.images for job in incoming)
        if count > load.max_jobs or (load.max_images is not None and images > load.max_images):
            errors.append(f"assignee={load.assignee_id}, jobs_after={count}, job_limit={load.max_jobs}, "
                f"images_after={images}, image_limit={load.max_images}, affected_jobs={[job.job_id for job in incoming]}")
    return errors


def reopening_jobs(storage: StorageContext, dataset_id: UUID, hashes: set[str], task: str) -> list[ReopeningJob]:
    from cvat.apps.engine.models import Job
    from cvat.apps.dataset_hub.job_frames import relative_frames

    if not hashes:
        return []
    client = configured_cvat()
    result: list[ReopeningJob] = []
    for row in storage.database.cvat_revert_tasks(dataset_id):
        if row.task != task and task not in row.label_tasks:
            continue
        meta = CVATDataMeta.model_validate_json(client.request("GET", f"tasks/{row.task_id}/data/meta", None).content)
        changed_frames = {index for index, frame in enumerate(meta.frames) if frame_hash(frame.name) in hashes}
        for job in Job.objects.filter(segment__task_id=row.task_id, type="annotation", assignee_id__isnull=False).select_related("segment__task__data"):
            if relative_frames(job) & changed_frames:
                result.append(ReopeningJob(job_id=job.id, assignee_id=job.assignee_id, images=job.segment.frame_count))
    return result


def assignment_loads(jobs: list[ReopeningJob]) -> list[CapacityLoad]:
    from cvat.apps.engine.models import HubWorkforceLimit, Job
    from cvat.apps.dataset_hub.workforce_capacity import active_annotation_jobs, capacity_task_ids, image_capacities

    limit = HubWorkforceLimit.objects.filter(pk=1).first()
    if limit is None or not jobs:
        return []
    people = sorted({job.assignee_id for job in jobs})
    capacities = image_capacities(people)
    counts: dict[int, int] = defaultdict(int)
    images: dict[int, int] = defaultdict(int)
    for job in Job.objects.filter(active_annotation_jobs(), type="annotation", assignee_id__in=people,
            segment__task_id__in=capacity_task_ids()).exclude(pk__in=[job.job_id for job in jobs]).select_related("segment__task__data"):
        counts[job.assignee_id] += 1
        images[job.assignee_id] += job.segment.frame_count
    return [CapacityLoad(assignee_id=person, active_jobs=counts[person], active_images=images[person],
        max_jobs=limit.max_active_jobs, max_images=capacities.get(person)) for person in people]
