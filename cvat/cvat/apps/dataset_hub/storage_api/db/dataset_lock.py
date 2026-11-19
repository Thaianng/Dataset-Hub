"""The per-dataset advisory lock that serializes version, sync, provision and export work.

The namespace string is part of the lock key, so it must not change while any running process may hold the lock.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg_pool import ConnectionPool

CHECKPOINT_LOCK_NAMESPACE = "dataset-version-checkpoint"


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


def release_checkpoint_lock(
    pool: ConnectionPool, connection: Any, dataset_id: UUID
) -> None:
    connection.execute(
        "SELECT pg_advisory_unlock(hashtext(%s), hashtext(%s))",
        (CHECKPOINT_LOCK_NAMESPACE, str(dataset_id)),
    )
    connection.commit()
    pool.putconn(connection)
