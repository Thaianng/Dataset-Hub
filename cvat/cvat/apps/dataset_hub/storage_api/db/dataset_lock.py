"""The per-dataset advisory lock that serializes version, sync, provision and export work.

The namespace string is part of the lock key, so it must not change while any running process may hold the lock.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg_pool import ConnectionPool

CHECKPOINT_LOCK_NAMESPACE = "dataset-version-checkpoint"
# How long a user action waits for synchronization of busy datasets before answering 409.
LOCK_WAIT_SECONDS = 10
# Background workers (provisioning, allocation, publication) queue this long behind the synchronizer.
WORKER_LOCK_WAIT_SECONDS = 2


def try_acquire_checkpoint_lock(pool: ConnectionPool, dataset_id: UUID) -> Any | None:
    connection = pool.getconn()
    row = connection.execute(
        "SELECT pg_try_advisory_lock(hashtext(%s), hashtext(%s))",
        (CHECKPOINT_LOCK_NAMESPACE, str(dataset_id)),
    ).fetchone()
    connection.commit()
    if row and row[0]:
        return connection
    pool.putconn(connection)
    return None


def acquire_checkpoint_lock(pool: ConnectionPool, dataset_id: UUID, timeout_seconds: float) -> Any | None:
    """Wait in Postgres' queue for the lock. Queued waiters are granted it as the holder releases it, and a
    later try-lock cannot jump ahead of them, so a busy background synchronizer does not starve users."""
    from psycopg import errors

    connection = pool.getconn()
    try:
        connection.execute("SELECT set_config('lock_timeout', %s, true)", (f"{max(1, round(timeout_seconds * 1000))}ms",))
        connection.execute(
            "SELECT pg_advisory_lock(hashtext(%s), hashtext(%s))",
            (CHECKPOINT_LOCK_NAMESPACE, str(dataset_id)),
        )
        connection.commit()
    except (errors.LockNotAvailable, errors.DeadlockDetected):
        connection.rollback()
        pool.putconn(connection)
        return None
    except BaseException:
        pool.putconn(connection)
        raise
    return connection


def release_checkpoint_lock(
    pool: ConnectionPool, connection: Any, dataset_id: UUID
) -> None:
    connection.execute(
        "SELECT pg_advisory_unlock(hashtext(%s), hashtext(%s))",
        (CHECKPOINT_LOCK_NAMESPACE, str(dataset_id)),
    )
    connection.commit()
    pool.putconn(connection)
