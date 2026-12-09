"""WorkerLeader: one holder across processes; the lock passes on release and on a dropped connection."""

import os
from uuid import uuid4

from psycopg_pool import ConnectionPool

from storage_api.database import DatabaseConnector
from storage_api.worker_lock import WorkerLeader


class LockDatabase:
    """Only the worker-lock methods of DatabaseConnector, each process with its own pool."""

    try_acquire_worker_lock = DatabaseConnector.try_acquire_worker_lock
    release_worker_lock = DatabaseConnector.release_worker_lock
    discard_worker_lock = DatabaseConnector.discard_worker_lock

    def __init__(self):
        self._pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=2, open=True)


def test_one_leader_and_handover():
    key = f"test:leader:{uuid4().hex}"
    first, second = LockDatabase(), LockDatabase()
    try:
        a, b = WorkerLeader(first, key), WorkerLeader(second, key)
        assert a.held() and a.held()
        assert not b.held()
        a.release()
        assert b.held() and not a.held()
        # The holder's connection dies: Postgres frees the lock and the other side takes over.
        b._connection.close()
        assert a.held()
        assert not b.held()
        a.release()
    finally:
        first._pool.close()
        second._pool.close()
