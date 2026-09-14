"""Synchronize saved CVAT jobs and keep review separate from immutable releases."""

from datetime import UTC, datetime
import hashlib
import json
from uuid import UUID, uuid4

from storage_api.annotation import commit_annotation
from storage_api.cvat_content import content_attributes
from storage_api.cvat_annotations import CVATAnnotationError, CVATAnnotations, CVATDataMeta, annotations_to_coco, frame_hash
from storage_api.cvat_client import CVATError, CVATJob, CVATTask, configured_cvat
from storage_api.db.cvat import CVATTaskRow
from storage_api.deps import StorageContext
from storage_api.models import AnnotationCommitRequest
from storage_api.s3 import landing_key


def checkpoint_cvat(storage: StorageContext, dataset_id: UUID, created_by: str) -> None:
    """Drain saved changes under the dataset lock before freezing their current state."""
    if storage.database.cvat_assignment_deletion(dataset_id) is not None:
        raise CVATError("Assignment deletion is pending; finish it before creating a version")
    for row in storage.database.cvat_tasks(dataset_id):
        if row.ready:
            sync_task(storage, row, created_by)


def task_revision(task: CVATTask, jobs: list[CVATJob]) -> str:
    return hashlib.sha256(json.dumps([
        task.updated_date, [job.model_dump(mode="json") for job in jobs],
    ], sort_keys=True).encode()).hexdigest()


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
    active = storage.database.active_dataset_image_hashes(row.dataset_id, storage.database.cvat_task_assets(row.task_id))
    known = {entry.job_id: entry for entry in storage.database.cvat_job_sync(row.task_id)}
    if set(known) - {job.id for job in jobs}:
        raise CVATError(f"Task {row.task_id}: a synchronized job was removed; reconcile its annotations before creating versions")
    for job in jobs:
        revision = hashlib.sha256(json.dumps([
            job.model_dump(mode="json"), definitions, meta.model_dump(mode="json"),
        ], sort_keys=True).encode()).hexdigest()
        if job.id in known and known[job.id].revision == revision:
            continue
        annotations = CVATAnnotations.model_validate_json(client.request("GET", f"jobs/{job.id}/annotations", None).content)
        selected = {frame_hash(frame.name) for index, frame in enumerate(meta.frames)
                    if job.start_frame <= index <= job.stop_frame and bytes.fromhex(frame_hash(frame.name)) in active}
        content, hashes = annotations_to_coco(annotations, meta, {label.id: label.name for label in labels}, selected,
            {label.id: text_attributes[label.name] for label in labels if label.name in text_attributes})
        if not hashes:
            continue
        if client.jobs(row.task_id) != jobs or client.task(row.task_id).updated_date != task.updated_date:
            raise CVATError(f"CVAT task {row.task_id} changed during synchronization; synchronization will retry")
        approved = job.stage == "acceptance" and job.state == "completed"
        original_name = f"cvat-job-{job.id}.json"
        key = landing_key(storage.s3.raw_root, "cvat", original_name, datetime.now(UTC), uuid4().hex)
        storage.s3.put_landing(key, content, "application/json")
        result = commit_annotation(storage.s3, storage.database, AnnotationCommitRequest(
            annotation_set_id=uuid4(), dataset_id=row.dataset_id, task=row.task,
            supersedes=known[job.id].annotation_set_id if job.id in known else None,
            annotation_format="coco", media_type="application/json", source_system="cvat",
            original_name=original_name, landing_key=key, created_by=created_by,
            assets=hashes, metadata={"cvat_task_id": row.task_id, "cvat_job_id": job.id, "cvat_revision": revision, "cvat_stage": job.stage, "cvat_state": job.state},
        ), storage.settings.max_annotation_bytes, "accepted" if approved else "pending")
        storage.database.finish_cvat_job_sync(job.id, row.task_id, revision, approved,
            result.annotation_set.annotation_set_id, [bytes.fromhex(value) for value in hashes])
        storage.database.finish_cvat_checkpoint(row.task_id, result.annotation_set.annotation_set_id)
    if client.jobs(row.task_id) != jobs or client.task(row.task_id).updated_date != task.updated_date:
        raise CVATError(f"CVAT task {row.task_id} changed during synchronization; synchronization will retry")
    storage.database.finish_cvat_sync(row.task_id, source_revision)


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
