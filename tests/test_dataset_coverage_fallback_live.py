"""While a dataset's newest revision is still being counted, the catalog shows the last finished counts."""

import os
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from storage_api.dataset_coverage import last_task_coverage


def test_pending_coverage_falls_back_to_the_last_finished_counts() -> None:
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        @contextmanager
        def comparison_connection():
            yield connection

        storage = SimpleNamespace(database=SimpleNamespace(comparison_connection=comparison_connection))
        user, dataset, untouched = uuid4(), uuid4(), uuid4()
        connection.execute("INSERT INTO users(user_id,display_name) VALUES(%s,%s)", (user, str(user)))
        for identifier in (dataset, untouched):
            connection.execute("INSERT INTO datasets(dataset_id,owner_id,slug,pretty_name) VALUES(%s,%s,%s,'coverage fallback')",
                (identifier, user, str(identifier)))
        for key, state, coverage, age in [("older", "ready", 3, "2 hours"), ("last", "ready", 7, "1 hour"), ("current", "queued", None, "1 minute")]:
            connection.execute("INSERT INTO comparison_indexes(index_key,dataset_id,kind,state,task_coverage,created_at) "
                "VALUES(%s,%s,'working',%s,%s,clock_timestamp()-%s::interval)",
                (f"v3:test-{key}-{uuid4().hex}", dataset, state,
                 None if coverage is None else Jsonb([{"task": "object-detection", "n_labeled_assets": coverage}]), age))
        try:
            assert last_task_coverage(storage, dataset, 10) == {"object-detection": 7}
            assert last_task_coverage(storage, dataset, 5) == {}, "counts above the current image total are not shown"
            assert last_task_coverage(storage, untouched, 10) == {}
        finally:
            connection.rollback()
