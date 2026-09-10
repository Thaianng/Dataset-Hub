"""Resume CVAT synchronization from persisted revisions, including after restarts."""

import logging
from threading import Event, Thread

from storage_api.cvat_sync import sync_task, task_revision
from storage_api.cvat_client import CVATError, configured_cvat
from storage_api.deps import StorageContext

logger = logging.getLogger(__name__)


def synchronize(storage: StorageContext, stopped: Event) -> None:
    while not stopped.wait(3):
        try:
            for dataset_id in storage.database.cvat_sync_datasets():
                client = configured_cvat()
                rows = storage.database.cvat_tasks(dataset_id)
                pending = False
                for row in rows:
                    if not row.ready:
                        continue
                    try:
                        revision = task_revision(client.task(row.task_id), client.jobs(row.task_id))
                        pending = pending or row.sync_error is not None or row.sync_revision != revision
                    except CVATError as error:
                        storage.database.fail_cvat_sync(row.task_id, str(error))
                        logger.warning("CVAT revision check failed; retrying", extra={"task_id": row.task_id, "error": str(error)})
                        pending = True
                if not pending:
                    continue
                lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
                if lock is None:
                    continue
                try:
                    if storage.database.working_state(dataset_id).reverting_to is not None:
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


def start_sync_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=synchronize, args=(storage, stopped), name="cvat-sync", daemon=True)
    worker.start()
    return worker
