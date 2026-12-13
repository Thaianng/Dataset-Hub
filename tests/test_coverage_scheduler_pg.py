"""Integration cases restricted to the disposable benchmark socket."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from storage_api import comparison_builder as builder
from storage_api import dataset_coverage
from storage_api.database import DatabaseConnector
from storage_api.db.comparisons import queue_index

pytestmark = pytest.mark.skipif(not os.environ.get("HUB_SYNTHETIC_ROOT"), reason="private test cluster only")


@pytest.fixture
def sandbox():
    from benchmark_coverage_scheduler import verify_cluster
    database = DatabaseConnector(verify_cluster(), 1, 6)
    database.open()
    owner, dataset = uuid4(), uuid4()
    try:
        with database.comparison_connection() as conn:
            conn.execute("INSERT INTO users(user_id,display_name) VALUES (%s,%s)", (owner, str(owner)))
            conn.execute("INSERT INTO datasets(dataset_id,owner_id,slug,pretty_name) VALUES(%s,%s,%s,'synthetic')",
                         (dataset, owner, str(dataset)))
        yield SimpleNamespace(database=database), dataset
    finally:
        with database.comparison_connection() as conn:
            conn.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset,))
            conn.execute("DELETE FROM users WHERE user_id=%s", (owner,))
        database.close()


def test_concurrent_bootstrap_cannot_duplicate_a_ticket(sandbox):
    storage, dataset = sandbox
    key, revision = builder.working_key(storage, dataset)
    gate = Barrier(4, timeout=5)

    def request(size):
        gate.wait()
        return queue_index(storage.database, key, dataset, None, "working", revision, size)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(request, (0, 30000, 0, 0)))
    assert all(ticket.index_key == key and ticket.state == "queued" for ticket in results)
    with storage.database.comparison_connection() as conn:
        assert conn.execute("SELECT count(*) FROM comparison_indexes WHERE dataset_id=%s", (dataset,)).fetchone() == (1,)


@pytest.mark.parametrize("change", ["revision", "generation", "restore"])
def test_publish_checks_state_after_coverage(sandbox, monkeypatch, change):
    storage, dataset = sandbox
    db = storage.database
    key, revision = builder.working_key(storage, dataset)
    index = queue_index(db, key, dataset, None, "working", revision, 0)
    original = dataset_coverage.cache_task_coverage

    def concurrent_change(connection, index_key):
        original(connection, index_key)
        with db.comparison_connection() as other:
            statement = {
                "revision": "UPDATE datasets SET working_content_revision=working_content_revision+1 WHERE dataset_id=%s",
                "generation": "UPDATE datasets SET working_generation=working_generation+1 WHERE dataset_id=%s",
                "restore": "UPDATE datasets SET working_revert_version='fixture' WHERE dataset_id=%s",
            }[change]
            other.execute(statement, (dataset,))

    monkeypatch.setattr(dataset_coverage, "cache_task_coverage", concurrent_change)
    monkeypatch.setattr(builder, "members", lambda *_: iter(()))
    if change == "revision":
        builder.build_index(storage, index, Event())
        assert builder.working_key(storage, dataset)[0] != key
    else:
        with pytest.raises(ValueError, match="restored or replaced"):
            builder.build_index(storage, index, Event())
    with db.comparison_connection() as conn:
        actual = conn.execute("SELECT state,task_coverage,completed_at IS NOT NULL FROM comparison_indexes "
                              "WHERE index_key=%s", (key,)).fetchone()
        assert actual == (("ready", [], True) if change == "revision" else ("queued", None, False))
