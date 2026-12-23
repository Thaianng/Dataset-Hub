"""Look for jobs finished without being looked at; prod runs no rqscheduler, so this polls like the other Hub workers."""

import logging
from threading import Event, Thread

from django.db import close_old_connections

from storage_api.deps import StorageContext
from storage_api.worker_lock import WorkerLeader

logger = logging.getLogger(__name__)
POLL_SECONDS = 300
WORKER_LOCK = "dataset-hub:job-alert-worker"


def run_job_alerts(storage: StorageContext, stopped: Event) -> None:
    from cvat.apps.dataset_hub.job_alerts import check_finished_jobs

    leader = WorkerLeader(storage.database, WORKER_LOCK)
    try:
        while not stopped.wait(POLL_SECONDS):
            try:
                close_old_connections()
                if leader.held():
                    check_finished_jobs()
            except Exception:
                logger.exception("Job alert check failed; retrying")
            finally:
                close_old_connections()
    finally:
        leader.release()


def start_job_alert_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=run_job_alerts, args=(storage, stopped), name="hub-job-alerts", daemon=True)
    worker.start()
    return worker
