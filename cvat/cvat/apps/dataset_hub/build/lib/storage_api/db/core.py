"""Lookup dùng chung, không thuộc riêng domain nào."""

from uuid import UUID

from psycopg_pool import ConnectionPool

from storage_api.errors import NotFoundError


def require_dataset(pool: ConnectionPool, dataset_id: UUID) -> None:
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT 1 FROM datasets WHERE dataset_id = %s",
            (dataset_id,),
        ).fetchone()
    if row is None:
        raise NotFoundError(f"dataset does not exist: dataset_id={str(dataset_id)!r}")
