"""Replace image tasks through native uploads, preserving labels and job ownership.

Each replacement retains its full image catalogue, including removed images, so
revert can create another physical task containing the older version's images.
The caller holds the dataset lock and publishes its pending operation first.
"""

import hashlib
from uuid import UUID

from storage_api.cvat_annotations import frame_hash
from storage_api.cvat_client import CVATError, configured_cvat
from storage_api.cvat_rebuild_models import JobSnapshot, TaskReplacement, TaskSnapshot
from storage_api.cvat_revert import TaskRevert, editable_image_labels, image_label_document, native_meta, prepare_tasks, apply_native_tasks
from storage_api.db import cvat_rebuilds as records
from storage_api.db.cvat import CVATTaskRow
from storage_api.deps import StorageContext
from storage_api.workspace_models import ImageLabels


def snapshot(storage: StorageContext, row: CVATTaskRow) -> TaskSnapshot:
    from cvat.apps.engine import models
    from cvat.apps.dataset_hub.job_frames import relative_frames

    prior = records.previous(storage.database, row.task_id)
    if prior is not None and prior.target_task_id is None:
        return prior.config
    if not row.ready:
        raise CVATError(f"Finish the native upload before compacting: task_id={row.task_id}")
    task = models.Task.objects.select_related("data").get(pk=row.task_id)
    if task.data_id is None:
        raise CVATError(f"CVAT task has no uploaded data: task_id={row.task_id}")
    if task.project_id is None or task.data.start_frame != 0 or task.data.get_frame_step() != 1:
        raise CVATError(f"Cannot rebuild a task outside the Hub image layout: task_id={row.task_id}")
    native_jobs = models.Job.objects.filter(segment__task_id=row.task_id)
    if native_jobs.exclude(type="annotation").exists():
        raise CVATError(f"CVAT task has ground-truth or consensus jobs; export and resolve them before compacting: task_id={row.task_id}")
    if models.RelatedFile.objects.filter(data_id=task.data_id).exists():
        raise CVATError(f"CVAT task contains related context files; preserve them before compacting: task_id={row.task_id}")
    meta = native_meta(row.task_id)
    catalogue = [digest.hex() for digest in storage.database.cvat_task_assets(row.task_id)]
    assignments: dict[str, int] = {}
    definitions: dict[int, JobSnapshot] = {}
    if prior is not None:
        for job in prior.config.jobs:
            current_id = prior.config.target_jobs.get(job.native_id, job.native_id)
            definitions[current_id] = job.model_copy(update={"native_id": current_id})
            assignments.update({digest: current_id for digest in job.hashes})
    seen: set[str] = set()
    for job in native_jobs.select_related("segment__task__data").order_by("pk"):
        hashes = [frame_hash(meta.frames[index].name) for index in sorted(relative_frames(job))]
        overlap = seen & set(hashes)
        if overlap:
            raise CVATError(f"Overlapping job images cannot be replaced without changing ownership: task_id={row.task_id}, hashes={sorted(overlap)}")
        seen.update(hashes)
        assignments.update({digest: job.id for digest in hashes})
        definitions[job.id] = JobSnapshot(native_id=job.id, hashes=hashes, assignee_id=job.assignee_id)
    missing = set(catalogue) - assignments.keys()
    if missing:
        raise CVATError(f"Task image catalogue has no preserved job ownership: task_id={row.task_id}, hashes={sorted(missing)}")
    jobs = [definition.model_copy(update={"hashes": [digest for digest in catalogue if assignments[digest] == identifier]})
        for identifier, definition in definitions.items() if identifier in assignments.values()]
    return TaskSnapshot(name=task.name, project_id=task.project_id, owner_id=task.owner_id,
        assignee_id=task.assignee_id, organization_id=task.organization_id, bug_tracker=task.bug_tracker,
        subset=task.subset, catalogue=catalogue, frames=meta.frames, jobs=jobs, target_jobs={})


def validate_rebuilds(storage: StorageContext, dataset_id: UUID, labels: dict[str, list[ImageLabels]]) -> None:
    """Reject unsupported layouts and label formats before publishing the pending operation."""
    replaced = records.superseded(storage.database, dataset_id)
    for row in storage.database.cvat_revert_tasks(dataset_id):
        if row.task_id not in replaced:
            config = snapshot(storage, row)
            for digest in set(config.catalogue) & labels.keys():
                for entry in editable_image_labels(labels[digest]):
                    image_label_document(entry, digest)


def upload_replacement(storage: StorageContext, replacement: TaskReplacement) -> TaskReplacement:
    client = configured_cvat()
    current = replacement
    if current.target_task_id is None:
        marker = " [Hub rebuild " + hashlib.sha256(f"{current.operation_key}/{current.source_task_id}".encode()).hexdigest()[:20] + "]"
        name = current.config.name[:256 - len(marker)] + marker
        candidate = client.task_by_name(current.config.project_id, name)
        if candidate is None:
            path = "tasks" if current.config.organization_id is None else f"tasks?org_id={current.config.organization_id}"
            from storage_api.cvat_client import CVATTask
            candidate = CVATTask.model_validate_json(client.request("POST", path,
                {"name": name, "project_id": current.config.project_id, "assignee_id": None}).content)
        current = current.model_copy(update={"target_task_id": candidate.id})
        records.save(storage.database, current)
    if current.request_id is None:
        if client.task(current.target_task_id).data is not None:
            raise CVATError(f"Rebuild upload has no persisted request ID; inspect the native request before retrying: task_id={current.target_task_id}")
        binding = client.cloud_binding()
        keys: dict[str, str] = {}
        for digest in current.hashes:
            blob = storage.database.blob(bytes.fromhex(digest))
            if blob is None or blob.s3_bucket != binding.bucket or not blob.s3_key.startswith(binding.prefix):
                raise CVATError(f"Rebuild image is unavailable in the bound cloud storage: content_sha256={digest}")
            keys[digest] = blob.s3_key
        wanted = set(current.hashes)
        groups = [[keys[digest] for digest in job.hashes if digest in wanted] for job in current.config.jobs]
        groups = [group for group in groups if group]
        request_id = client.attach_cloud_image_jobs(current.target_task_id, binding.id,
            [key for group in groups for key in group], groups)
        current = current.model_copy(update={"request_id": request_id})
        records.save(storage.database, current)
    client.wait_for_request(current.request_id)
    meta = native_meta(current.target_task_id)
    actual = [frame_hash(frame.name) for frame in meta.frames]
    if len(actual) != len(current.hashes) or set(actual) != set(current.hashes) or meta.deleted_frames:
        raise CVATError(f"Rebuilt task does not contain the exact active images: task_id={current.target_task_id}, expected={len(current.hashes)}, actual={len(actual)}, deleted_frames={meta.deleted_frames}")
    return current


def finish_replacement(storage: StorageContext, replacement: TaskReplacement, labels: dict[str, list[ImageLabels]], actor: str) -> None:
    from cvat.apps.engine import models
    from cvat.apps.engine.serializers import JobWriteSerializer
    from cvat.apps.dataset_hub.job_frames import relative_frames
    from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction

    current = upload_replacement(storage, replacement) if replacement.hashes else replacement
    plans: list[TaskRevert] = []
    pairs: dict[int, int] = {}
    target_by_hash: dict[str, int] = {}
    if current.target_task_id is not None:
        if current.phase == "planned":
            candidate_jobs = models.Job.objects.filter(segment__task_id=current.target_task_id)
            if (models.LabeledShape.objects.filter(job__in=candidate_jobs).exists()
                or models.LabeledImage.objects.filter(job__in=candidate_jobs).exists()
                or models.LabeledTrack.objects.filter(job__in=candidate_jobs).exists()):
                raise CVATError(f"Staged replacement was edited before activation; preserve these annotations before resuming: task_id={current.target_task_id}")
        from cvat.apps.dataset_hub.frame_orientation import sync_task_orientations
        sync_task_orientations(storage, current.dataset_id, current.target_task_id)
        source = next(row for row in storage.database.cvat_revert_tasks(current.dataset_id) if row.task_id == current.source_task_id)
        plans = prepare_tasks([source.model_copy(update={"task_id": current.target_task_id, "ready": True})], labels,
            storage.database.cvat_label_aliases(current.dataset_id))
        meta = native_meta(current.target_task_id)
        for job in models.Job.objects.filter(segment__task_id=current.target_task_id).select_related("segment__task__data"):
            hashes = {frame_hash(meta.frames[index].name) for index in relative_frames(job)}
            matches = [definition for definition in current.config.jobs if set(definition.hashes) & set(current.hashes) == hashes]
            if len(matches) != 1:
                raise CVATError(f"Rebuilt job does not match a unique original ownership group: task_id={current.target_task_id}, job_id={job.id}")
            pairs[matches[0].native_id] = job.id
            target_by_hash.update({digest: job.id for digest in hashes})
        if len(pairs) != sum(bool(set(job.hashes) & set(current.hashes)) for job in current.config.jobs):
            raise CVATError(f"Rebuilt task is missing an original job group: task_id={current.target_task_id}")
    current = current.model_copy(update={"config": current.config.model_copy(update={"target_jobs": pairs}), "phase": "active"})
    records.activate(storage.database, current, actor)
    records.save(storage.database, current)
    with capacity_transaction():
        models.Job.objects.filter(segment__task_id=current.source_task_id).update(assignee_id=None)
        apply_native_tasks(plans)
        if current.target_task_id is not None:
            models.Task.objects.filter(pk=current.target_task_id).update(name=current.config.name,
                owner_id=current.config.owner_id, assignee_id=current.config.assignee_id,
                bug_tracker=current.config.bug_tracker, subset=current.config.subset)
            for original in current.config.jobs:
                if original.native_id in pairs:
                    job = models.Job.objects.get(pk=pairs[original.native_id])
                    serializer = JobWriteSerializer(job, data={"assignee": original.assignee_id}, partial=True,
                        context={"hub_version_restore": True})
                    serializer.is_valid(raise_exception=True)
                    serializer.save()
            frames = {frame_hash(frame.name): index for index, frame in enumerate(native_meta(current.target_task_id).frames)}
            for issue in models.Issue.objects.filter(job__segment__task_id=current.source_task_id):
                digest = frame_hash(current.config.frames[issue.frame].name)
                if digest in frames:
                    issue.job_id = target_by_hash[digest]
                    issue.frame = frames[digest]
                    issue.save(update_fields=["job_id", "frame"])
    if current.target_task_id is not None:
        storage.database.finish_cvat_upload(current.target_task_id)
    # Native deletion is retryable after activation; retained issues already belong to the replacement.
    with capacity_transaction():
        original = models.Task.objects.filter(pk=current.source_task_id).first()
        if original is not None:
            original.delete()
    records.save(storage.database, current.model_copy(update={"phase": "complete"}))


def rebuild_tasks(storage: StorageContext, dataset_id: UUID, labels: dict[str, list[ImageLabels]], operation_key: str, actor: str) -> None:
    """Resume staged replacements before planning any new logical task slots."""
    for replacement in records.pending(storage.database, dataset_id, operation_key):
        finish_replacement(storage, replacement, labels, actor)
    replaced = records.superseded(storage.database, dataset_id)
    for row in storage.database.cvat_revert_tasks(dataset_id):
        if row.task_id in replaced:
            continue
        config = snapshot(storage, row)
        wanted = [digest for digest in config.catalogue if digest in labels]
        prior = records.previous(storage.database, row.task_id)
        empty = prior is not None and prior.target_task_id is None
        actual = [] if empty else [frame_hash(frame.name) for frame in config.frames]
        if set(actual) == set(wanted):
            continue
        replacement = TaskReplacement(operation_key=operation_key, dataset_id=dataset_id, source_task_id=row.task_id,
            target_task_id=None, request_id=None, config=config, hashes=wanted, phase="planned")
        records.save(storage.database, replacement)
        finish_replacement(storage, replacement, labels, actor)
