"""Resume CVAT synchronization from persisted revisions, including after restarts."""

import logging
from threading import Event, Thread

from storage_api.cvat_sync import sync_task, task_revision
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


def synchronize(storage: StorageContext, stopped: Event) -> None:
    while not stopped.wait(3):
        try:
            close_native_connections()
            for dataset_id in storage.database.cvat_sync_datasets():
                if storage.database.cvat_assignment_deletion(dataset_id) is not None:
                    continue
                client = configured_cvat()
                rows = storage.database.cvat_tasks(dataset_id)
                pending = False
                for row in rows:
                    try:
                        task = client.task(row.task_id)
                        if not row.ready:
                            continue
                        revision = task_revision(task, client.jobs(row.task_id))
                        pending = pending or row.sync_error is not None or row.sync_revision != revision
                    except CVATError as error:
                        if remove_missing_remote_task(storage, row.task_id, error):
                            continue
                        storage.database.fail_cvat_sync(row.task_id, str(error))
                        logger.warning("CVAT revision check failed; retrying", extra={"task_id": row.task_id, "error": str(error)})
                        pending = True
                if not pending:
                    continue
                lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
                if lock is None:
                    continue
                try:
                    if storage.database.working_state(dataset_id).reverting_to is not None or storage.database.cvat_assignment_deletion(dataset_id) is not None:
                        continue
                    for row in storage.database.cvat_tasks(dataset_id):
                        if not row.ready:
                            continue
                        try:
                            sync_task(storage, row, "system:cvat-sync")
                        except Exception as error:
                            # Keep the error visible and retry this persisted task on the next poll.
                            storage.database.fail_cvat_sync(row.task_id, str(error))
                            logger.exception("CVAT synchronization failed; retrying", extra={"task_id": row.task_id})
                finally:
                    storage.database.release_dataset_version_lock(lock, dataset_id)
        except Exception:
            # A database outage must not permanently stop the synchronization service.
            logger.exception("CVAT synchronization poll failed; retrying")
        finally:
            close_native_connections()


def start_sync_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=synchronize, args=(storage, stopped), name="cvat-sync", daemon=True)
    worker.start()
    return worker
