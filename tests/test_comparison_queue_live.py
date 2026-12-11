"""Comparison index queue: small indexes are not starved behind a huge one, and the current
working index of an unchanged dataset is kept instead of being rebuilt every day."""

import os
from uuid import uuid4

import psycopg
import pytest

from storage_api.comparison_worker import EXPIRE_WORKING_INDEXES, NEXT_INDEX, PURGE_UNUSED_ARTIFACTS


@pytest.fixture
def connection():
    """Everything happens in one transaction that is rolled back, so the running worker never sees it."""
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        dataset = connection.execute("SELECT dataset_id FROM datasets WHERE deleted_at IS NULL LIMIT 1").fetchone()
        if dataset is None:
            pytest.skip("hubtest has no dataset")
        # Park the real queue so only this test's rows are candidates.
        connection.execute("UPDATE comparison_indexes SET state='ready' WHERE state IN ('queued','building')")
        # Age the real rows of the fixture dataset so they neither supersede nor cool down the test's rows.
        connection.execute("UPDATE comparison_indexes SET created_at=created_at-interval '30 days' WHERE dataset_id=%s", dataset)
        connection.dataset_id = dataset[0]
        yield connection
        connection.rollback()


def add(connection, total: int, age: str, state: str = "queued", kind: str = "working") -> str:
    key = f"v3:test-{uuid4().hex}"
    connection.execute("INSERT INTO comparison_indexes(index_key,dataset_id,kind,state,total,created_at) "
        "VALUES (%s,%s,%s,%s,%s,clock_timestamp()-%s::interval)", (key, connection.dataset_id, kind, state, total, age))
    return key


def next_key(connection) -> str:
    return connection.execute(NEXT_INDEX).fetchone()[0]


def test_small_indexes_go_before_a_huge_older_one(connection):
    huge = add(connection, 957_520, "2 hours", kind="version")
    small = add(connection, 30_000, "1 minute", kind="version")
    assert next_key(connection) == small
    connection.execute("UPDATE comparison_indexes SET state='ready' WHERE index_key=%s", (small,))
    assert next_key(connection) == huge


def test_an_interrupted_build_resumes_first_and_long_waits_are_not_starved(connection):
    waiting = add(connection, 900_000, "7 hours", kind="version")
    small = add(connection, 10, "1 minute", kind="version")
    assert next_key(connection) == waiting, "over 6 hours in the queue beats size"
    building = add(connection, 500_000, "1 minute", state="building", kind="version")
    assert next_key(connection) == building
    assert small


def test_only_the_newest_working_index_of_a_dataset_is_built(connection):
    stale_building = add(connection, 30_000, "40 minutes", state="building")
    stale_queued = add(connection, 30_000, "20 minutes")
    newest = add(connection, 30_000, "1 minute")
    assert next_key(connection) == newest, "older revisions of the same dataset are skipped, even an interrupted build"
    connection.execute("UPDATE comparison_indexes SET state='ready' WHERE index_key=%s", (newest,))
    assert connection.execute(NEXT_INDEX).fetchone() is None
    assert stale_building and stale_queued


def test_only_replaced_or_failed_working_indexes_expire(connection):
    current = add(connection, 100, "2 days", state="ready")
    connection.execute(EXPIRE_WORKING_INDEXES)
    assert connection.execute("SELECT 1 FROM comparison_indexes WHERE index_key=%s", (current,)).fetchone(), \
        "the dataset's current index stays while nothing newer exists"

    failed = add(connection, 100, "2 days", state="failed")
    replaced = add(connection, 100, "3 days", state="ready")
    building = add(connection, 100, "3 days", state="building")
    newer = add(connection, 100, "1 minute", state="queued")
    connection.execute(EXPIRE_WORKING_INDEXES)
    left = {row[0] for row in connection.execute("SELECT index_key FROM comparison_indexes WHERE index_key = ANY(%s)",
                                                  ([current, failed, replaced, building, newer],))}
    assert left == {building, newer}


def test_a_recently_rebuilt_dataset_waits_in_proportion_to_its_size(connection):
    add(connection, 30_000, "20 minutes", state="ready")
    big = add(connection, 30_000, "1 minute")
    assert connection.execute(NEXT_INDEX).fetchone() is None, "30k images wait an hour after the last rebuild"
    small = add(connection, 1_000, "30 seconds")
    assert next_key(connection) == small, "1k images wait only two minutes, and 20 have passed"
    assert big


def test_label_rows_no_annotation_set_uses_are_purged(connection):
    used = connection.execute("SELECT content_sha256, task, annotation_format, annotation_set_id FROM annotation_sets LIMIT 1").fetchone()
    if used is None:
        pytest.skip("hubtest has no annotation set")
    digest, task, fmt, owner = used
    keys = {
        "used": f"v3:{bytes(digest).hex()}:{task}:{fmt}",
        "deleted": f"v3:{uuid4().hex}{uuid4().hex}:{task}:{fmt}",
        "legacy": f"v2:{uuid4().hex}",
    }
    connection.execute("DELETE FROM comparison_artifacts WHERE artifact_key=%s", (keys["used"],))
    for key in keys.values():
        connection.execute("INSERT INTO comparison_artifacts(artifact_key,annotation_set_id,state,row_count) VALUES (%s,%s,'ready',1)", (key, owner))
        connection.execute("INSERT INTO comparison_label_rows(artifact_key,reference,object_hashes,label_count,label) "
            "VALUES (%s,'a.png','{}',0,'{}')", (key,))
    connection.execute(PURGE_UNUSED_ARTIFACTS, (100000,))
    left = {key for (key,) in connection.execute("SELECT artifact_key FROM comparison_label_rows WHERE artifact_key=ANY(%s)", (list(keys.values()),))}
    assert left == {keys["used"]}, "only the artifact an annotation set still uses keeps its label rows"
