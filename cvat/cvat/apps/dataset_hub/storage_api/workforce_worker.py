"""Resume enabled allocation queues and team changes without duplicating jobs."""

import logging
from threading import Event, Thread

from django.db import close_old_connections

from storage_api.deps import StorageContext

logger = logging.getLogger(__name__)


def run_allocation(storage: StorageContext, stopped: Event) -> None:
    from cvat.apps.dataset_hub.workforce_allocation import allocate_pending
    from cvat.apps.engine.models import HubAllocation, HubDatasetEngagement
    from cvat.apps.dataset_hub.engagement_release import release_engagement

    while not stopped.wait(5):
        try:
            close_old_connections()
            from cvat.apps.dataset_hub.workforce_review import sync_project_managers
            sync_project_managers()
            for engagement_id in HubDatasetEngagement.objects.filter(closed_at=None, released_version=None).values_list("pk", flat=True):
                if stopped.is_set():
                    return
                try:
                    release_engagement(storage, engagement_id)
                except Exception as error:
                    # Persist publication failures and retry without losing admin acceptance.
                    HubDatasetEngagement.objects.filter(pk=engagement_id).update(release_error=f"{type(error).__name__}: {error}")
                    logger.exception("Accepted version publication failed; retrying", extra={"engagement_id": engagement_id})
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


def start_allocation_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=run_allocation, args=(storage, stopped), name="hub-allocation", daemon=True)
    worker.start()
    return worker
