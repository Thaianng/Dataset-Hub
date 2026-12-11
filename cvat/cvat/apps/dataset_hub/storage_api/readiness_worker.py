"""Recompute the readiness of large datasets whose labels changed, once per batch of changes.

schema.sql (dataset_readiness_flush) only marks a large dataset at COMMIT; this worker recomputes it
outside every writer's transaction, so a CVAT checkpoint no longer holds the shared job lock while the
whole dataset is counted. Every server process polls; SKIP LOCKED gives each due dataset to one of them.
"""

import logging
from threading import Event, Thread

from storage_api.deps import StorageContext

logger = logging.getLogger(__name__)
POLL_SECONDS = 5


def refresh_due(storage: StorageContext) -> bool:
    """Recompute one due dataset; False when none is due.

    The claim commits before the recount so writers never wait on it; a failed recount marks the
    dataset again for the next poll.
    """
    with storage.database.comparison_connection() as connection:
        target = connection.execute("SELECT dataset_readiness_claim_due()").fetchone()[0]
        connection.commit()
        if target is None:
            return False
        try:
            connection.execute("SELECT dataset_readiness_recompute(%s)", (target,))
            connection.commit()
        except Exception:
            connection.rollback()
            connection.execute("INSERT INTO dataset_readiness_stale (dataset_id) VALUES (%s) ON CONFLICT DO NOTHING", (target,))
            connection.commit()
            raise
    return True


def run_readiness_worker(storage: StorageContext, stopped: Event) -> None:
    while not stopped.wait(POLL_SECONDS):
        try:
            while not stopped.is_set() and refresh_due(storage):
                pass
        except Exception:
            logger.exception("Readiness refresh failed; retrying")


def start_readiness_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=run_readiness_worker, args=(storage, stopped), name="hub-readiness", daemon=True)
    worker.start()
    return worker
