"""Hard delete of a dataset's registry rows against the real hubtest PostgreSQL.

Each test owns a throwaway dataset whose aliases all point at one existing blob,
so nothing else in hubtest is touched and no blob becomes an orphan.
"""

import os
from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from psycopg_pool import ConnectionPool

from storage_api.db.datasets import delete_dataset
from storage_api.db.garbage import delete_unreferenced_blobs


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    with ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=2, open=True) as pool:
        yield pool


def make_dataset(pool: ConnectionPool, aliases: int, reverting: str | None = None) -> UUID:
    dataset = uuid4()
    with pool.connection() as connection:
        owner = connection.execute("SELECT user_id FROM users LIMIT 1").fetchone()
        blob = connection.execute("SELECT content_sha256 FROM blobs LIMIT 1").fetchone()
        if owner is None or blob is None:
            pytest.skip("hubtest needs a user and a blob")
        connection.execute(
            "INSERT INTO datasets(dataset_id, slug, pretty_name, owner_id) VALUES (%s, %s, 'delete fixture', %s)",
            (dataset, "delete-fixture-" + dataset.hex, owner[0]),
        )
        connection.execute(
            """INSERT INTO image_aliases(alias_id, content_sha256, dataset_id, source_system, original_name,
                   landing_key, batch_id, ingest_date)
               SELECT gen_random_uuid(), %s, %s, 'test', 'item-' || n, 'delete-fixture/' || n, 'delete-fixture',
                   CURRENT_DATE
               FROM generate_series(1, %s) AS n""",
            (blob[0], dataset, aliases),
        )
        if reverting is not None:
            connection.execute("UPDATE datasets SET working_revert_version=%s WHERE dataset_id=%s", (reverting, dataset))
    return dataset


def gone(pool: ConnectionPool, dataset: UUID) -> bool:
    with pool.connection() as connection:
        return connection.execute(
            "SELECT NOT EXISTS (SELECT 1 FROM datasets WHERE dataset_id=%s)"
            " AND NOT EXISTS (SELECT 1 FROM image_aliases WHERE dataset_id=%s)", (dataset, dataset),
        ).fetchone()[0]


def test_a_dataset_stuck_in_an_unfinished_revert_can_still_be_deleted(pool: ConnectionPool) -> None:
    dataset = make_dataset(pool, 3, reverting="v-stuck")
    delete_dataset(pool, dataset)
    assert gone(pool, dataset)


def test_an_orphaned_audio_blob_can_be_collected(pool: ConnectionPool) -> None:
    # Audio blobs carry a row in `audio`; GC used to fail on its foreign key and roll back.
    digest = os.urandom(32)
    key = "test/delete-fixture/" + digest.hex() + ".wav"
    with pool.connection() as connection:
        connection.execute(
            "INSERT INTO blobs(content_sha256, kind, s3_bucket, s3_key, size_bytes, mime, status, ingest_date)"
            " VALUES (%s, 'audio', 'test', %s, 1, 'audio/wav', 'active', CURRENT_DATE)", (digest, key),
        )
        connection.execute(
            "INSERT INTO audio(content_sha256, duration_ms, sample_rate, channels, codec) VALUES (%s, 1000, 16000, 1, 'pcm')",
            (digest,),
        )
    try:
        assert delete_unreferenced_blobs(pool, [digest]) == [key]
    finally:
        with pool.connection() as connection:
            connection.execute("DELETE FROM audio WHERE content_sha256=%s", (digest,))
            connection.execute("DELETE FROM blobs WHERE content_sha256=%s", (digest,))
