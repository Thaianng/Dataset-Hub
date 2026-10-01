"""Check catalog facets against imported labels in the populated database."""

import os
from uuid import UUID

from psycopg_pool import ConnectionPool

from storage_api.db.datasets import search_datasets
from storage_api.models import DatasetSearchRequest


def test_catalog_task_facets_include_imports_and_combine_with_or() -> None:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        import pytest

        pytest.skip("Requires populated integration database")
    with ConnectionPool(database_url) as pool:
        with pool.connection() as connection:
            imported = connection.execute("""
                SELECT DISTINCT d.dataset_id, s.task
                FROM datasets d
                JOIN dataset_readiness r ON r.dataset_id = d.dataset_id
                JOIN annotation_sets s ON s.dataset_id = d.dataset_id
                WHERE d.deleted_at IS NULL AND d.task_categories = '{}'
                  AND s.discarded_at IS NULL
                  AND NOT EXISTS (
                    SELECT 1 FROM annotation_sets newer
                    WHERE newer.supersedes = s.annotation_set_id
                      AND newer.discarded_at IS NULL
                  )
            """).fetchall()
        assert imported, "Integration database needs labels imported without task metadata"
        tasks = sorted({str(row[1]) for row in imported})[:2]
        assert len(tasks) == 2, "Integration database needs two distinct imported tasks"
        singles: list[set[UUID]] = []
        for task in tasks:
            rows, total = search_datasets(pool, DatasetSearchRequest(task_categories=[task], limit=500), None)
            ids = {UUID(str(row["dataset_id"])) for row in rows}
            assert total == len(ids), "Fixture exceeds catalog page limit"
            assert {row[0] for row in imported if row[1] == task} <= ids
            singles.append(ids)
        rows, total = search_datasets(pool, DatasetSearchRequest(task_categories=tasks, limit=500), None)
        union = singles[0] | singles[1]
        assert {UUID(str(row["dataset_id"])) for row in rows} == union
        assert total == len(union)
        rows, total = search_datasets(
            pool, DatasetSearchRequest(task_categories=tasks, modalities=["audio"], limit=500), None,
        )
        assert all("audio" in row["modalities"] for row in rows)
        assert {UUID(str(row["dataset_id"])) for row in rows} <= union
        assert total == len(rows)
        owners = {row["owner_id"] for row in search_datasets(pool, DatasetSearchRequest(limit=500), None)[0]}
        owner = next(iter(owners))
        rows, total = search_datasets(pool, DatasetSearchRequest(owner_ids=[owner], limit=500), None)
        assert rows and total == len(rows) and all(row["owner_id"] == owner for row in rows)
        from uuid import uuid4

        rows, total = search_datasets(pool, DatasetSearchRequest(owner_ids=[owner], limit=500), uuid4())
        assert rows == [] and total == 0, "Owner facet must not bypass dataset membership"
