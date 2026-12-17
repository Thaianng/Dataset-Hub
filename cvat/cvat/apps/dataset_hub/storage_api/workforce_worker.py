"""Resume enabled allocation queues and team changes without duplicating jobs."""

import logging
import time
from threading import Event, Thread

from django.db import close_old_connections

from storage_api.deps import StorageContext
from storage_api.worker_lock import WorkerLeader

logger = logging.getLogger(__name__)
RELEASE_RETRY_SECONDS = 30
RELEASE_RETRY_MAX_SECONDS = 120
WORKER_LOCK = "dataset-hub:allocation-worker"
HANDOVER_INTERVAL_SECONDS = 60


def run_allocation(storage: StorageContext, stopped: Event) -> None:
    from cvat.apps.dataset_hub.workforce_allocation import allocate_pending
    from cvat.apps.engine.models import HubAllocation, HubDatasetEngagement
    from cvat.apps.dataset_hub.engagement_release import release_engagement

    # A failing publication re-runs the CVAT checkpoint of every task; back off instead of every 5 seconds.
    retry_at: dict[int, tuple[float, float, str]] = {}
    handover_at = 0.0
    # One allocator across every server process and pod: each pass takes the global capacity lock,
    # so extra copies only queue behind one another (and behind annotators' saves) on it.
    leader = WorkerLeader(storage.database, WORKER_LOCK)
    try:
        while not stopped.wait(5):
            try:
                if not leader.held():
                    continue
                close_old_connections()
                from cvat.apps.dataset_hub.workforce_review import sync_project_managers
                sync_project_managers()
                if time.monotonic() >= handover_at:
                    # Sprint ends are by date: checking once a minute is plenty.
                    handover_at = time.monotonic() + HANDOVER_INTERVAL_SECONDS
                    try:
                        from cvat.apps.dataset_hub.sprint_lock import hand_over_ended_sprints
                        hand_over_ended_sprints()
                    except Exception:
                        logger.exception("Sprint handover failed; retrying")
                for engagement_id, recorded in HubDatasetEngagement.objects.filter(closed_at=None, released_version=None) \
                        .values_list("pk", "release_error"):
                    if stopped.is_set():
                        return
                    due, delay, failure = retry_at.get(engagement_id, (0.0, 0.0, ""))
                    # Someone acted on the failure (a new acceptance clears it): retry now.
                    if time.monotonic() < due and recorded == failure:
                        continue
                    try:
                        release_engagement(storage, engagement_id)
                        retry_at.pop(engagement_id, None)
                    except Exception as error:
                        # Persist publication failures and retry without losing admin acceptance.
                        failure = f"{type(error).__name__}: {error}"
                        HubDatasetEngagement.objects.filter(pk=engagement_id).update(release_error=failure)
                        logger.exception("Accepted version publication failed; retrying", extra={"engagement_id": engagement_id})
                        delay = min(RELEASE_RETRY_MAX_SECONDS, max(RELEASE_RETRY_SECONDS, delay * 2))
                        retry_at[engagement_id] = (time.monotonic() + delay, delay, failure)
                for dataset_id in HubAllocation.objects.order_by("dataset_id").values_list("dataset_id", flat=True).iterator(chunk_size=100):
                    if stopped.is_set():
                        return
                    with storage.database.comparison_connection() as connection:
                        exists = connection.execute("SELECT 1 FROM datasets WHERE dataset_id=%s", (dataset_id,)).fetchone()
                    if exists is None:
                        HubAllocation.objects.filter(pk=dataset_id).delete()
                        continue
                    try:
                        allocate_pending(storage.database, dataset_id)
                    except Exception as error:
                        # Persist the root cause for the manager and retry the durable queue.
                        HubAllocation.objects.filter(pk=dataset_id).update(error=f"{type(error).__name__}: {error}")
                        logger.exception("Allocation failed; queue retained for retry", extra={"dataset_id": str(dataset_id)})
            except Exception:
                logger.exception("Allocation poll failed; retrying")
            finally:
                close_old_connections()
    finally:
        # Hand the lock over at once instead of when the pooled connection closes.
        leader.release()


def start_allocation_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=run_allocation, args=(storage, stopped), name="hub-allocation", daemon=True)
    worker.start()
    return worker
