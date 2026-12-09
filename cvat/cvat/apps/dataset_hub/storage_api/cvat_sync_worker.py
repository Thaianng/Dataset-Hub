"""Resume CVAT synchronization from persisted revisions, including after restarts."""

import logging
import time
from threading import Event, Thread
from uuid import UUID

from storage_api.cvat_sync import CVATTaskChanged, native_task_revision, sync_task
from storage_api.cvat_client import CVATError, CVATRequestError, configured_cvat
from storage_api.deps import StorageContext
from storage_api.native_database import close_native_connections

logger = logging.getLogger(__name__)


def remove_missing_remote_task(storage: StorageContext, task_id: int, error: CVATError) -> bool:
    if not isinstance(error, CVATRequestError) or error.status_code != 404:
        return False
    dataset_id = storage.database.cvat_task_dataset(task_id)
    if dataset_id is None:
        return True
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        return True
    try:
        if storage.database.cvat_assignment_deletion(dataset_id) is not None or storage.database.working_state(dataset_id).reverting_to is not None:
            return True
        from storage_api.cvat_projects import reconcile_missing_tasks
        reconcile_missing_tasks(storage, dataset_id)
        project = storage.database.cvat_project(dataset_id)
        if project is not None:
            try:
                configured_cvat().project(project.project_id)
            except CVATRequestError as project_error:
                if project_error.status_code != 404:
                    raise
                storage.database.delete_cvat_project_mapping(dataset_id)
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)
    return True


WORKER_LOCK = "dataset-hub:cvat-sync-worker"
FAILURE_RETRY_SECONDS = 30
FAILURE_RETRY_MAX_SECONDS = 300
# task_id -> (next attempt, current delay, CVAT revision that failed). Only the poller thread touches it.
_failures: dict[int, tuple[float, float, str]] = {}


def changed_tasks(storage: StorageContext, dataset_id: UUID) -> set[int] | None:
    """Ready tasks of the dataset whose CVAT revision moved past the last synchronized one, read from the CVAT
    tables of this process. Missing tasks go through the REST reconciliation. None: the dataset changed shape."""
    from cvat.apps.engine.models import Task
    changed: set[int] = set()
    for row in storage.database.cvat_tasks(dataset_id):
        try:
            if not row.ready:
                if not Task.objects.filter(pk=row.task_id).exists():
                    raise Task.DoesNotExist
                continue
            revision = native_task_revision(row.task_id)
            failed = _failures.get(row.task_id)
            # A task that keeps failing on the same revision waits; a new save (new revision) retries at once.
            if row.sync_error is not None and failed is not None and failed[2] == revision and time.monotonic() < failed[0]:
                continue
            if row.sync_error is not None or row.sync_revision != revision:
                changed.add(row.task_id)
        except Task.DoesNotExist:
            try:
                configured_cvat().task(row.task_id)
            except CVATError as error:
                if remove_missing_remote_task(storage, row.task_id, error):
                    return None
                storage.database.fail_cvat_sync(row.task_id, str(error))
                logger.warning("CVAT revision check failed; retrying", extra={"task_id": row.task_id, "error": str(error)})
            changed.add(row.task_id)
    return changed


def provisioning(storage: StorageContext, dataset_id: UUID) -> bool:
    with storage.database.comparison_connection() as connection:
        return connection.execute("SELECT 1 FROM cvat_provision_runs WHERE dataset_id=%s AND state='queued'",
            (dataset_id,)).fetchone() is not None


def synchronize_dataset(storage: StorageContext, dataset_id: UUID) -> None:
    if storage.database.cvat_assignment_deletion(dataset_id) is not None:
        return
    # Job creation advances step by step under the same lock; yield to it rather than starve it while
    # annotators keep saving. Saved work stays in CVAT and synchronizes once the run finishes.
    if provisioning(storage, dataset_id):
        return
    changed = changed_tasks(storage, dataset_id)
    if not changed:
        return
    for row in storage.database.cvat_tasks(dataset_id):
        if not row.ready or row.task_id not in changed:
            continue
        # Job creation polls with a try-lock every 2 s, so it never wins the lock released between two tasks here.
        # Stop between tasks once a run is queued; otherwise it waits for the whole backlog (minutes on production).
        if provisioning(storage, dataset_id):
            return
        # One task per lock hold: users queued for the lock (provisioning, publishing) get it between tasks,
        # and this try-lock yields to them instead of starting the next task.
        lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
        if lock is None:
            return
        try:
            if storage.database.working_state(dataset_id).reverting_to is not None or storage.database.cvat_assignment_deletion(dataset_id) is not None:
                return
            # Read again under the lock: a version checkpoint may have synchronized it meanwhile.
            fresh = next((entry for entry in storage.database.cvat_tasks(dataset_id) if entry.task_id == row.task_id), None)
            if fresh is not None and fresh.ready:
                sync_task(storage, fresh, "system:cvat-sync")
            _failures.pop(row.task_id, None)
        except CVATTaskChanged:
            # Not a failure: the task's revision moved, so the next poll takes it again without backing off.
            logger.info("CVAT task changed during synchronization; retrying", extra={"task_id": row.task_id})
        except Exception as error:
            # Keep the error visible and retry this persisted task, backing off while its revision stays put.
            storage.database.fail_cvat_sync(row.task_id, str(error))
            logger.exception("CVAT synchronization failed; retrying", extra={"task_id": row.task_id})
            delay = min(FAILURE_RETRY_MAX_SECONDS, max(FAILURE_RETRY_SECONDS, _failures.get(row.task_id, (0.0, 0.0, ""))[1] * 2))
            try:
                _failures[row.task_id] = (time.monotonic() + delay, delay, native_task_revision(row.task_id))
            except Exception:
                logger.warning("CVAT revision unavailable; retrying the task on the next poll", extra={"task_id": row.task_id})
        finally:
            storage.database.release_dataset_version_lock(lock, dataset_id)


def synchronize(storage: StorageContext, stopped: Event) -> None:
    """One poller across all server processes: the others wait for the session lock of the one running."""
    lock = None
    while not stopped.wait(3):
        try:
            if lock is not None:
                try:
                    lock.execute("SELECT 1")
                    lock.commit()
                except Exception:
                    # The connection dropped with its lock; another process may take over.
                    storage.database.discard_worker_lock(lock)
                    lock = None
            if lock is None:
                lock = storage.database.try_acquire_worker_lock(WORKER_LOCK)
                if lock is None:
                    continue
            close_native_connections()
            for dataset_id in storage.database.cvat_sync_datasets():
                synchronize_dataset(storage, dataset_id)
        except Exception:
            # A database outage must not permanently stop the synchronization service.
            logger.exception("CVAT synchronization poll failed; retrying")
        finally:
            close_native_connections()
    if lock is not None:
        storage.database.release_worker_lock(lock, WORKER_LOCK)


def start_sync_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=synchronize, args=(storage, stopped), name="cvat-sync", daemon=True)
    worker.start()
    return worker
