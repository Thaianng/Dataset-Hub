"""Synchronize saved CVAT jobs and keep review separate from immutable releases."""

from datetime import UTC, datetime
import hashlib
import json
from uuid import UUID, uuid4

from storage_api.image_orientation import METADATA_KEY as ORIENTATION_KEY
from storage_api.annotation import commit_annotation
from storage_api.cvat_label_bundle import LABEL_PARTITION_REVISION, partition_labels
from storage_api.cvat_content import content_attributes, named_fields
from storage_api.cvat_attributes import label_specs
from storage_api.cvat_annotations import CVATAnnotationError, CVATAnnotations, CVATDataMeta, annotations_to_coco, frame_hash
from storage_api.cvat_client import CVATError, CVATJob, CVATTask, configured_cvat
from storage_api.db.cvat import CVATTaskRow, CVATJobCheckpoint, publish_checkpoints
from storage_api.deps import StorageContext
from storage_api.models import AnnotationCommitRequest
from storage_api.s3 import landing_key


class CVATTaskChanged(CVATError):
    """An annotator saved while the task was being read; its new revision is picked up on the next pass."""


def checkpoint_cvat(storage: StorageContext, dataset_id: UUID, created_by: str, task_ids: set[int] | None = None) -> None:
    """Drain saved changes under the dataset lock before freezing their current state.

    task_ids limits the drain to those tasks (a download of a few jobs need not read the whole dataset).
    """
    if storage.database.cvat_assignment_deletion(dataset_id) is not None:
        raise CVATError("Assignment deletion is pending; finish it before creating a version")
    for row in storage.database.cvat_tasks(dataset_id):
        if row.ready and (task_ids is None or row.task_id in task_ids):
            sync_task(storage, row, created_by)


def job_assets(storage: StorageContext, dataset_id: UUID, job_ids: list[int]) -> tuple[dict[str, list[str]], set[int]]:
    """Content SHA-256 of each job's images, and the tasks the jobs belong to."""
    from cvat.apps.engine.models import Image, Job
    from cvat.apps.dataset_hub.job_frames import relative_frames
    tasks = {row.task_id for row in storage.database.cvat_tasks(dataset_id)}
    jobs = list(Job.objects.filter(pk__in=job_ids, type="annotation", segment__task_id__in=tasks)
        .select_related("segment__task__data"))
    missing = sorted(set(job_ids) - {job.pk for job in jobs})
    if missing:
        raise ValueError(f"Job không thuộc dataset này hoặc đã bị xoá: {missing[:20]}")
    result: dict[str, list[str]] = {}
    for job in sorted(jobs, key=lambda item: item.pk):
        paths = Image.objects.filter(data_id=job.segment.task.data_id, frame__in=relative_frames(job)).values_list("path", flat=True)
        result[str(job.pk)] = sorted(frame_hash(path) for path in paths)
    return result, {job.segment.task_id for job in jobs}


def task_revision(task: CVATTask, jobs: list[CVATJob]) -> str:
    return checkpoint_revision(task.updated_date, jobs)


def checkpoint_revision(updated_date: str, jobs: list[CVATJob]) -> str:
    return hashlib.sha256(json.dumps([
        LABEL_PARTITION_REVISION, updated_date, [job.model_dump(mode="json") for job in jobs],
    ], sort_keys=True).encode()).hexdigest()


def native_task_revision(task_id: int) -> str:
    """Match the REST revision without a self-HTTP call while holding native locks."""
    from cvat.apps.engine.models import Job, SegmentType, Task
    from cvat.apps.dataset_hub.job_frames import relative_frames
    from rest_framework.serializers import DateTimeField

    timestamp = DateTimeField()
    task = Task.objects.get(pk=task_id)
    jobs = [CVATJob(id=job.pk, task_id=task_id, type=job.type, stage=job.stage, state=job.state,
        start_frame=job.segment.start_frame, stop_frame=job.segment.stop_frame,
        included_frames=sorted(relative_frames(job)) if job.segment.type == SegmentType.SPECIFIC_FRAMES else None,
        updated_date=timestamp.to_representation(job.updated_date))
        for job in Job.objects.filter(segment__task_id=task_id, type="annotation", hub_retired=False)
            .select_related("segment__task__data").order_by("-id")]
    return checkpoint_revision(timestamp.to_representation(task.updated_date), jobs)


def sync_task(storage: StorageContext, row: CVATTaskRow, created_by: str) -> None:
    """Persist immutable job drafts; only acceptance/completed snapshots are approved."""
    client = configured_cvat()
    task = client.task(row.task_id)
    jobs = client.jobs(row.task_id)
    source_revision = task_revision(task, jobs)
    if row.sync_revision == source_revision and row.sync_error is None:
        return
    meta = CVATDataMeta.model_validate_json(client.request("GET", f"tasks/{row.task_id}/data/meta", None).content)
    labels = client.labels(row.task_id)
    definitions = [label.model_dump(mode="json") for label in labels]
    text_attributes = content_attributes(labels)
    fields = named_fields(labels)
    try:
        custom = label_specs(labels)
    except ValueError as error:
        raise CVATAnnotationError(f"Task {row.task_id}: CVAT label attribute is invalid: {error}") from error
    active = storage.database.active_dataset_image_hashes(row.dataset_id, storage.database.cvat_task_assets(row.task_id))
    known = {entry.job_id: entry for entry in storage.database.cvat_job_sync(row.task_id)}
    from cvat.apps.engine.models import Image, Job
    retired = list(Job.objects.filter(segment__task_id=row.task_id, hub_retired=True).values_list("pk", flat=True))
    # Checkpoints record the corrected orientation their labels were drawn with.
    oriented = {frame_hash(path): orientation for path, orientation in Image.objects.filter(data__task__id=row.task_id)
        .exclude(hub_orientation=1).values_list("path", "hub_orientation")}
    if set(known) - {job.id for job in jobs} - set(retired):
        raise CVATError(f"Task {row.task_id}: a synchronized job was removed; reconcile its annotations before creating versions")
    checkpoints: list[CVATJobCheckpoint] = []
    for job in jobs:
        revision = hashlib.sha256(json.dumps([
            LABEL_PARTITION_REVISION, job.model_dump(mode="json"), definitions, meta.model_dump(mode="json"),
        ], sort_keys=True).encode()).hexdigest()
        if job.id in known and known[job.id].revision == revision:
            continue
        annotations = CVATAnnotations.model_validate_json(client.request("GET", f"jobs/{job.id}/annotations", None).content)
        frames = set(job.included_frames) if job.included_frames is not None else range(job.start_frame, job.stop_frame + 1)
        selected = {frame_hash(frame.name) for index, frame in enumerate(meta.frames)
                    if index in frames and bytes.fromhex(frame_hash(frame.name)) in active}
        content, hashes = annotations_to_coco(annotations, meta, {label.id: label.name for label in labels}, selected,
            {label.id: text_attributes[label.name] for label in labels if label.name in text_attributes},
            {label.id: fields[label.name] for label in labels if label.name in fields}, custom)
        if not hashes:
            continue
        if client.jobs(row.task_id) != jobs or client.task(row.task_id).updated_date != task.updated_date:
            raise CVATTaskChanged(f"CVAT task {row.task_id} changed during synchronization; synchronization will retry")
        approved = job.stage == "acceptance" and job.state == "completed"
        bundle_id = uuid4()
        identifiers: list[UUID] = []
        for annotation_task, part in partition_labels(content, sorted({row.task, *row.label_tasks}), row.task).items():
            original_name = f"cvat-job-{job.id}-{annotation_task}.json"
            key = landing_key(storage.s3.raw_root, "cvat", original_name, datetime.now(UTC), uuid4().hex)
            storage.s3.put_landing(key, part, "application/json")
            result = commit_annotation(storage.s3, storage.database, AnnotationCommitRequest(
                annotation_set_id=uuid4(), dataset_id=row.dataset_id, task=annotation_task,
                supersedes=None,
                annotation_format="coco", media_type="application/json", source_system="cvat",
                original_name=original_name, landing_key=key, created_by=created_by,
                assets=hashes, metadata={"cvat_staged_snapshot": True, "cvat_pending_snapshot": True,
                    "cvat_bundle_id": str(bundle_id), "cvat_bundle_anchor": not identifiers, "cvat_task_id": row.task_id, "cvat_job_id": job.id,
                    "cvat_revision": revision, "cvat_stage": job.stage, "cvat_state": job.state,
                    **({ORIENTATION_KEY: {digest: oriented[digest] for digest in sorted(hashes) if digest in oriented}}
                       if oriented.keys() & set(hashes) else {})},
            ), storage.settings.max_annotation_bytes, "accepted" if approved else "pending")
            identifiers.append(result.annotation_set.annotation_set_id)
        checkpoints.append(CVATJobCheckpoint(job_id=job.id, revision=revision, approved=approved,
            annotation_set_id=identifiers[0], annotation_set_ids=identifiers,
            assets=[bytes.fromhex(value) for value in hashes]))
    from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction
    with capacity_transaction():
        if native_task_revision(row.task_id) != source_revision:
            raise CVATTaskChanged(f"CVAT task {row.task_id} changed during synchronization; synchronization will retry")
        with storage.database.comparison_connection() as connection:
            publish_checkpoints(connection, row.task_id, source_revision, checkpoints, retired)


def delete_cvat_tasks(storage: StorageContext, dataset_id: UUID) -> None:
    rows = storage.database.cvat_tasks(dataset_id)
    project = storage.database.cvat_project(dataset_id)
    if not rows and project is None:
        return
    client = configured_cvat()
    for row in rows:
        client.delete_task(row.task_id)
    if project is not None:
        client.delete_project(project.project_id)
