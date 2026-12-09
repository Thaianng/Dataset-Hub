"""Verify readiness triggers in a real database without committing test data.

Writes to annotation_sets/annotation_set_assets recompute readiness once per transaction at COMMIT. These tests
roll back instead of committing, so `flush()` fires the deferred recompute where a commit would.
"""

import os
from uuid import uuid4

import psycopg
import pytest


def flush(connection: psycopg.Connection) -> None:
    connection.execute("SET CONSTRAINTS dataset_readiness_pending_flush IMMEDIATE")
    connection.execute("SET CONSTRAINTS dataset_readiness_pending_flush DEFERRED")


def test_readiness_counts_current_labels_independently_of_review() -> None:
    if not os.environ.get("DATABASE_URL"):
        import pytest
        pytest.skip("Requires populated integration database")
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        try:
            dataset_id, annotation_id = uuid4(), uuid4()
            hashes = connection.execute("SELECT content_sha256 FROM images LIMIT 2").fetchall()
            assert len(hashes) == 2, "Integration database needs two existing images"
            connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) SELECT %s,%s,'Readiness test',owner_id FROM datasets LIMIT 1",
                               (dataset_id, f"readiness-test-{dataset_id}"))
            for index, (digest,) in enumerate(hashes):
                connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                    original_name,landing_key,batch_id,ingest_date) VALUES (%s,%s,%s,'test',%s,%s,'test',current_date)""",
                    (uuid4(), digest, dataset_id, f"image-{index}.png", f"test-{index}"))
            connection.execute("""INSERT INTO annotation_sets(annotation_set_id,dataset_id,content_sha256,task,
                annotation_format,media_type,source_system,original_name,landing_key,created_by,asset_reference_count,review_status)
                SELECT %s,%s,content_sha256,task,annotation_format,media_type,'test','test.json','test',created_by,2,'pending'
                FROM annotation_sets LIMIT 1""", (annotation_id, dataset_id))
            connection.execute("INSERT INTO annotation_set_assets(annotation_set_id,asset_index,content_sha256) VALUES (%s,%s,%s)",
                               (annotation_id, 0, hashes[0][0]))
            flush(connection)
            query = "SELECT n_assets,n_labeled_assets,n_unlabeled_assets,readiness FROM dataset_readiness WHERE dataset_id=%s"
            assert connection.execute(query, (dataset_id,)).fetchone() == (2, 1, 1, "partial_labels")
            connection.execute("INSERT INTO annotation_set_assets(annotation_set_id,asset_index,content_sha256) VALUES (%s,%s,%s)",
                               (annotation_id, 1, hashes[1][0]))
            flush(connection)
            for status in ("pending", "accepted", "rejected"):
                connection.execute("UPDATE annotation_sets SET review_status=%s WHERE annotation_set_id=%s", (status, annotation_id))
                flush(connection)
                assert connection.execute(query, (dataset_id,)).fetchone() == (2, 2, 0, "ready")
            connection.execute("UPDATE annotation_sets SET discarded_at=now() WHERE annotation_set_id=%s", (annotation_id,))
            flush(connection)
            assert connection.execute(query, (dataset_id,)).fetchone() == (2, 0, 2, "unlabeled")
        finally:
            connection.rollback()


def test_label_writes_recompute_readiness_once_at_commit() -> None:
    """Production: one label commit ran four full recomputes of a 30k-image dataset (3-7 s each) in one transaction."""
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("Requires populated integration database")
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        try:
            dataset_id, annotation_id = uuid4(), uuid4()
            (digest,) = connection.execute("SELECT content_sha256 FROM images LIMIT 1").fetchone()
            connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) SELECT %s,%s,'Readiness test',owner_id FROM datasets LIMIT 1",
                               (dataset_id, f"readiness-test-{dataset_id}"))
            connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                original_name,landing_key,batch_id,ingest_date) VALUES (%s,%s,%s,'test','image.png','test-0','test',current_date)""",
                (uuid4(), digest, dataset_id))
            query = "SELECT n_assets,n_labeled_assets,n_annotation_sets,readiness FROM dataset_readiness WHERE dataset_id=%s"
            # Datasets and images still recompute at once: a new dataset is read back in the transaction that made it.
            assert connection.execute(query, (dataset_id,)).fetchone() == (1, 0, 0, "unlabeled")
            connection.execute("""INSERT INTO annotation_sets(annotation_set_id,dataset_id,content_sha256,task,
                annotation_format,media_type,source_system,original_name,landing_key,created_by,asset_reference_count,review_status)
                SELECT %s,%s,content_sha256,task,annotation_format,media_type,'test','test.json','test',created_by,1,'pending'
                FROM annotation_sets LIMIT 1""", (annotation_id, dataset_id))
            connection.execute("INSERT INTO annotation_set_assets(annotation_set_id,asset_index,content_sha256) VALUES (%s,0,%s)",
                               (annotation_id, digest))
            connection.execute("UPDATE annotation_sets SET review_status='accepted' WHERE annotation_set_id=%s", (annotation_id,))
            # Three label statements leave one pending recompute for this dataset, not three finished ones.
            pending = "SELECT count(*) FROM dataset_readiness_pending WHERE dataset_id=%s AND transaction_id=pg_current_xact_id()"
            assert connection.execute(pending, (dataset_id,)).fetchone() == (1,)
            assert connection.execute(query, (dataset_id,)).fetchone() == (1, 0, 0, "unlabeled")
            flush(connection)
            assert connection.execute(query, (dataset_id,)).fetchone() == (1, 1, 1, "ready")
            assert connection.execute(pending, (dataset_id,)).fetchone() == (0,)
        finally:
            connection.rollback()
