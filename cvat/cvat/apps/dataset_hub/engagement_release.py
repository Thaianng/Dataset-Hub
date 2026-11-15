"""Publish one immutable dataset version after every job passes admin acceptance.

The allocation worker retries this durable engagement state. Dataset locks serialize
releases; the native capacity lock prevents edits between checkpoint verification
and publication. A deterministic version name recovers cross-database commits.
"""

from hashlib import sha256
from uuid import UUID

from django.contrib.auth import get_user_model

from cvat.apps.dataset_hub.frame_review import require_complete_review
from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction
from cvat.apps.engine.models import HubDatasetEngagement, Job
from storage_api.cvat_client import configured_cvat
from storage_api.cvat_sync import checkpoint_cvat, task_revision
from storage_api.deps import StorageContext
from storage_api.errors import ConflictError
from storage_api.models import FreezeVersionRequest, VersionSelector, SplitRatio, VersionReviewRequest
from storage_api.versioning import freeze_version


def assert_checkpoint_current(storage: StorageContext, dataset_id: UUID) -> str:
    revisions: list[str] = []
    for row in storage.database.cvat_tasks(dataset_id):
        client = configured_cvat()
        if not row.ready:
            raise ConflictError(f"CVAT task #{row.task_id} is still being provisioned")
        revision = task_revision(client.task(row.task_id), client.jobs(row.task_id))
        if row.sync_error or row.sync_revision != revision:
            raise ConflictError(f"CVAT task #{row.task_id} changed after synchronization; retry publication")
        revisions.append(f"{row.task_id}:{revision}")
    return sha256("|".join(sorted(revisions)).encode()).hexdigest()


def engagement_jobs(storage: StorageContext, dataset_id: UUID) -> list[Job]:
    tasks = [row.task_id for row in storage.database.cvat_tasks(dataset_id)]
    return list(Job.objects.filter(segment__task_id__in=tasks, type="annotation").select_related("segment__task__data"))


def release_engagement(storage: StorageContext, engagement_id: int) -> None:
    engagement = HubDatasetEngagement.objects.get(pk=engagement_id)
    if engagement.closed_at is not None or engagement.released_version is not None:
        return
    jobs = engagement_jobs(storage, engagement.dataset_id)
    if not jobs or any((job.stage, job.state) != ("acceptance", "completed") for job in jobs):
        return
    lock = storage.database.try_acquire_dataset_version_lock(engagement.dataset_id)
    if lock is None:
        return
    try:
        with storage.database.comparison_connection() as db:
            pending = db.execute("SELECT state FROM cvat_provision_runs WHERE dataset_id=%s AND state <> 'completed'", (engagement.dataset_id,)).fetchone()
        if pending:
            raise ConflictError(f"Job creation is {pending[0]}; finish it before publishing the accepted version")
        if storage.database.active_prelabel_run_for_dataset(engagement.dataset_id) is not None:
            raise ConflictError("Prelabel is still running; accepted version will publish when it finishes")
        if storage.database.working_state(engagement.dataset_id).reverting_to is not None:
            raise ConflictError("Dataset update is still running; finish it before publishing the accepted version")
        checkpoint_cvat(storage, engagement.dataset_id, "system:admin-acceptance")
        with capacity_transaction():
            engagement.refresh_from_db()
            if engagement.closed_at is not None or engagement.released_version is not None:
                return
            jobs = engagement_jobs(storage, engagement.dataset_id)
            if not jobs or any((job.stage, job.state) != ("acceptance", "completed") for job in jobs):
                raise ConflictError("Jobs changed during publication; complete admin acceptance again")
            for job in jobs:
                require_complete_review(job)
            revision = assert_checkpoint_current(storage, engagement.dataset_id)
            actor = storage.database.resolve_cvat_user(engagement.accepted_by) if engagement.accepted_by is not None else None
            if actor is None or not (actor.is_admin or get_user_model().objects.filter(pk=engagement.accepted_by, is_active=True, is_superuser=True).exists()):
                raise ConflictError("The accepting Hub administrator is missing or inactive; repeat admin acceptance")
            dataset = storage.database.dataset(engagement.dataset_id)
            if dataset is None:
                raise ConflictError(f"Dataset {engagement.dataset_id} is unavailable")
            name = f"cvat-engagement-{engagement.pk}"
            version = storage.database.version_by_dataset(engagement.dataset_id, name)
            if version is None:
                freeze_version(storage.s3, storage.database, storage.iceberg, FreezeVersionRequest(
                    dataset_id=engagement.dataset_id, dataset_name=dataset["slug"], dataset_version=name,
                    created_by=actor.display_name, selector=VersionSelector(dataset_id=engagement.dataset_id,
                        cvat_engagement_id=engagement.pk, cvat_review_revision=revision),
                    split=SplitRatio(train=100, val=0, test=0),
                ))
                version = storage.database.version_by_dataset(engagement.dataset_id, name)
            if version is None:
                raise ConflictError(f"Accepted version {name} was not persisted")
            if version["selector"].get("cvat_engagement_id") != engagement.pk or version["selector"].get("cvat_review_revision") != revision:
                raise ConflictError(f"Version {name} belongs to different accepted content; publication cannot overwrite it")
            if version["release_status"] == "pending":
                storage.database.review_version(engagement.dataset_id, name, actor.user_id, actor.display_name,
                    VersionReviewRequest(expected_status="pending", status="approved", note=f"Admin accepted every image in engagement #{engagement.pk}"))
            elif version["release_status"] != "approved":
                raise ConflictError(f"Version {name} was rejected; resolve its release review before closing the engagement")
            engagement.released_version = name
            engagement.release_error = ""
            engagement.save(update_fields=["released_version", "release_error"])
    finally:
        storage.database.release_dataset_version_lock(lock, engagement.dataset_id)
