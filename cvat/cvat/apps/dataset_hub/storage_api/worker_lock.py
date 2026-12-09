"""Run a polling worker in one process across all server pods and processes."""

import logging
from typing import Any

logger = logging.getLogger(__name__)


class WorkerLeader:
    """A session advisory lock held on its own pooled connection while this process leads.

    held() takes the lock when it is free and checks that the connection holding it is
    still alive; if the connection dropped, Postgres released the lock and another
    process may take over, so this one stands down until it wins the lock again.
    Only the worker thread that owns the instance may call it.
    """

    def __init__(self, database: Any, key: str):
        self._database = database
        self._key = key
        self._connection: Any | None = None

    def held(self) -> bool:
        if self._connection is not None:
            try:
                self._connection.execute("SELECT 1")
                self._connection.commit()
                return True
            except Exception:
                self._database.discard_worker_lock(self._connection)
                self._connection = None
                logger.warning("Worker lock connection dropped; standing down", extra={"lock": self._key})
        self._connection = self._database.try_acquire_worker_lock(self._key)
        return self._connection is not None

    def release(self) -> None:
        if self._connection is not None:
            connection, self._connection = self._connection, None
            try:
                self._database.release_worker_lock(connection, self._key)
            except Exception:
                logger.warning("Worker lock release failed", extra={"lock": self._key}, exc_info=True)
