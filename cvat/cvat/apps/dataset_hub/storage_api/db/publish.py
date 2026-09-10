"""Quy trình phê duyệt publish (GOV-10) — phạm vi CHỈ chặn draft -> published
qua PATCH, xem ghi chú ở schema.sql::publish_requests.
"""

from typing import Any
from uuid import UUID, uuid4

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from storage_api.errors import ConflictError, NotFoundError

_COLUMNS = """
    p.request_id, p.dataset_id, ru.display_name AS requested_by,
    p.requested_at, p.status, rv.display_name AS reviewed_by,
    p.reviewed_at, p.note
"""
_JOIN = """
    FROM publish_requests p
    JOIN users ru ON ru.user_id = p.requested_by
    LEFT JOIN users rv ON rv.user_id = p.reviewed_by
"""


def create_request(pool: ConnectionPool, dataset_id: UUID, requested_by: UUID) -> UUID:
    request_id = uuid4()
    try:
        with pool.connection() as connection:
            connection.execute(
                "INSERT INTO publish_requests (request_id, dataset_id, requested_by) "
                "VALUES (%s, %s, %s)",
                (request_id, dataset_id, requested_by),
            )
    except UniqueViolation as error:
        raise ConflictError(
            f"a publish request is already pending for this dataset: "
            f"dataset_id={str(dataset_id)!r}"
        ) from error
    return request_id


def list_for_dataset(pool: ConnectionPool, dataset_id: UUID) -> list[dict[str, Any]]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                f"SELECT {_COLUMNS} {_JOIN} "
                "WHERE p.dataset_id = %s ORDER BY p.requested_at DESC",
                (dataset_id,),
            ).fetchall()


def review_request(
    pool: ConnectionPool,
    dataset_id: UUID,
    request_id: UUID,
    reviewed_by: UUID,
    approve: bool,
    note: str,
) -> dict[str, Any]:
    """approve=True cũng tự set datasets.status='published' trong CÙNG
    transaction — approve là hành động DUY NHẤT được phép đưa dataset sang
    published (xem routers/datasets.py::update_dataset chặn PATCH trực tiếp)."""
    new_status = "approved" if approve else "rejected"
    with pool.connection() as connection:
        row = connection.execute(
            "UPDATE publish_requests SET status = %s, reviewed_by = %s, "
            "reviewed_at = clock_timestamp(), note = %s "
            "WHERE request_id = %s AND dataset_id = %s AND status = 'pending' "
            "RETURNING request_id",
            (new_status, reviewed_by, note, request_id, dataset_id),
        ).fetchone()
        if row is None:
            raise NotFoundError(
                f"no pending publish request: request_id={str(request_id)!r}, "
                f"dataset_id={str(dataset_id)!r}"
            )
        if approve:
            connection.execute(
                "UPDATE datasets SET status = 'published', "
                "updated_at = clock_timestamp() WHERE dataset_id = %s",
                (dataset_id,),
            )
        with connection.cursor(row_factory=dict_row) as cursor:
            result = cursor.execute(
                f"SELECT {_COLUMNS} {_JOIN} WHERE p.request_id = %s",
                (request_id,),
            ).fetchone()
    assert result is not None
    return result
