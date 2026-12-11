"""Large datasets get their label readiness from the background refresh, small ones at COMMIT.

A CVAT checkpoint used to recount all of label-30k while publish_checkpoints held the shared job
lock, so annotators waited 3-7 s per checkpoint and hit 409 under load. The threshold is lowered
through the dataset_hub.readiness_defer_from setting so a three-image dataset counts as large.
"""

import os
import time
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest

from storage_api.database import DatabaseConnector
from storage_api.readiness_worker import refresh_due


@pytest.fixture
def dataset():
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
        owner = connection.execute("SELECT user_id FROM users WHERE is_admin LIMIT 1").fetchone()
        images = connection.execute("SELECT content_sha256 FROM blobs WHERE kind='image' AND status='active' LIMIT 3").fetchall()
        if owner is None or len(images) < 3:
            pytest.skip("hubtest needs an admin and three active images")
        identifier = uuid4()
        connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Deferred readiness',%s)",
            (identifier, "deferred-readiness-" + identifier.hex, owner[0]))
        for number, (image,) in enumerate(images):
            connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,original_name,
                landing_key,batch_id,attrs,ingest_date) VALUES(%s,%s,%s,'test',%s,%s,'deferred','{}',CURRENT_DATE)""",
                (uuid4(), image, identifier, f"{number}.png", f"deferred/{identifier.hex}/{number}"))
        yield identifier, [image for (image,) in images]
        connection.execute("SELECT set_config('dataset_hub.reverting','on',false)")
        labels = [row[0] for row in connection.execute("SELECT content_sha256 FROM annotation_sets WHERE dataset_id=%s", (identifier,))]
        connection.execute("DELETE FROM annotation_set_assets WHERE annotation_set_id IN (SELECT annotation_set_id FROM annotation_sets WHERE dataset_id=%s)", (identifier,))
        connection.execute("DELETE FROM annotation_sets WHERE dataset_id=%s", (identifier,))
        connection.execute("DELETE FROM blobs WHERE content_sha256=ANY(%s)", (labels,))
        connection.execute("DELETE FROM image_aliases WHERE dataset_id=%s", (identifier,))
        connection.execute("DELETE FROM dataset_readiness_stale WHERE dataset_id=%s", (identifier,))
        connection.execute("SELECT set_config('dataset_hub.audit_maintenance','on',false)")
        connection.execute("DELETE FROM audit_log WHERE dataset_id=%s", (identifier,))
        connection.execute("DELETE FROM datasets WHERE dataset_id=%s", (identifier,))


def label(connection, dataset_id, images) -> None:
    """Commit one label set covering the given images, as a CVAT checkpoint would."""
    digest = os.urandom(32)
    identifier = uuid4()
    with connection.transaction():
        connection.execute("INSERT INTO blobs(content_sha256,kind,s3_bucket,s3_key,size_bytes,mime,status,ingest_date) "
            "VALUES(%s,'annotation','test',%s,1,'application/json','active',CURRENT_DATE)", (digest, "deferred/" + digest.hex()))
        connection.execute("""INSERT INTO annotation_sets(annotation_set_id,dataset_id,content_sha256,task,annotation_format,
            media_type,source_system,original_name,landing_key,created_by,review_status,asset_reference_count)
            VALUES(%s,%s,%s,'object-detection','coco','application/json','test',%s,%s,'test','accepted',%s)""",
            (identifier, dataset_id, digest, identifier.hex + ".json", "deferred/" + identifier.hex, len(images)))
        for index, image in enumerate(images):
            connection.execute("INSERT INTO annotation_set_assets(annotation_set_id,asset_index,content_sha256) VALUES(%s,%s,%s)",
                (identifier, index, image))


def readiness(connection, dataset_id) -> tuple[int, int, bool]:
    labeled, sets = connection.execute("SELECT n_labeled_assets, n_annotation_sets FROM dataset_readiness WHERE dataset_id=%s",
        (dataset_id,)).fetchone()
    stale = connection.execute("SELECT 1 FROM dataset_readiness_stale WHERE dataset_id=%s", (dataset_id,)).fetchone() is not None
    return labeled, sets, stale


def test_a_large_dataset_is_marked_at_commit_and_refreshed_once_due(dataset):
    dataset_id, images = dataset
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
        connection.execute("SET dataset_hub.readiness_defer_from = '3'")
        label(connection, dataset_id, images[:1])
        label(connection, dataset_id, images[:2])
        assert readiness(connection, dataset_id) == (0, 0, True), "COMMIT only marks a large dataset"
        database = DatabaseConnector(os.environ["DATABASE_URL"], 1, 2)
        database._pool.open(wait=True, timeout=30)
        storage = SimpleNamespace(database=database)
        try:
            while refresh_due(storage):
                pass
            assert readiness(connection, dataset_id) == (0, 0, True), "not due before 30 s"
            connection.execute("UPDATE dataset_readiness_stale SET since = since - interval '1 minute' WHERE dataset_id=%s", (dataset_id,))
            while refresh_due(storage):
                pass
        finally:
            database._pool.close()
        # The server's own readiness worker may have taken the claim first; give it a moment.
        deadline = time.monotonic() + 10
        while readiness(connection, dataset_id) != (2, 2, False) and time.monotonic() < deadline:
            time.sleep(0.2)
        assert readiness(connection, dataset_id) == (2, 2, False), "one refresh counts every checkpoint since the mark"


def test_a_small_dataset_still_counts_at_commit(dataset):
    dataset_id, images = dataset
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
        label(connection, dataset_id, images)
        assert readiness(connection, dataset_id) == (3, 1, False)
