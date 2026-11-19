"""Audit log tối thiểu (SEC-09/AUD-02) — chỉ ghi hành động quản trị/thay đổi
quyền (tạo/xoá dataset, thêm/xoá/đổi role member, tạo user). KHÔNG log mọi
GET, không phải access log đầy đủ — xem ghi chú ở schema.sql::audit_log.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


def record(
    pool: ConnectionPool,
    actor_id: UUID | None,
    action: str,
    dataset_id: UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    with pool.connection() as connection:
        connection.execute(
            "INSERT INTO audit_log (actor_id, action, dataset_id, detail) "
            "VALUES (%s, %s, %s, %s)",
            (actor_id, action, dataset_id, Jsonb(detail or {})),
        )


def purge_before(pool: ConnectionPool, cutoff: datetime) -> int:
    """Retention: the append-only trigger lets only rows older than one year go."""
    with pool.connection() as connection:
        return connection.execute("DELETE FROM audit_log WHERE at < %s", (cutoff,)).rowcount


def list_for_dataset(
    pool: ConnectionPool, dataset_id: UUID, limit: int, offset: int
) -> tuple[list[dict[str, Any]], int]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            total_row = cursor.execute(
                "SELECT count(*) AS total FROM audit_log WHERE dataset_id = %s",
                (dataset_id,),
            ).fetchone()
            rows = cursor.execute(
                """
                SELECT a.audit_id, a.at, u.display_name AS actor, a.action,
                       a.dataset_id, a.detail
                FROM audit_log a
                LEFT JOIN users u ON u.user_id = a.actor_id
                WHERE a.dataset_id = %s
                ORDER BY a.at DESC
                LIMIT %s OFFSET %s
                """,
                (dataset_id, limit, offset),
            ).fetchall()
    total = int(total_row["total"]) if total_row is not None else 0
    return rows, total
