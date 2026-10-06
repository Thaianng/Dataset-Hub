"""Exercise opaque update plans against PostgreSQL without changing application data."""
import os
from uuid import uuid4

import pytest
from psycopg_pool import ConnectionPool

from storage_api.db.workspace_updates import read_update, store_update
from storage_api.db.assets import annotation_reference_rows, resolve_reference_rows


@pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="Requires PostgreSQL")
def test_saved_labels_keep_historical_names_without_crossing_committed_hashes() -> None:
    from datetime import UTC, datetime, timedelta

    dataset_id, other_dataset, annotation_id = uuid4(), uuid4(), uuid4()
    digest, other_digest = bytes([1]) * 32, bytes([2]) * 32
    created = datetime.now(UTC)
    with ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=1) as pool:
        with pool.connection() as connection:
            connection.execute("CREATE TEMP TABLE annotation_sets(annotation_set_id UUID, dataset_id UUID, created_at TIMESTAMPTZ)")
            connection.execute("CREATE TEMP TABLE annotation_set_assets(annotation_set_id UUID, content_sha256 BYTEA)")
            connection.execute("CREATE TEMP TABLE image_aliases(dataset_id UUID, content_sha256 BYTEA, original_name TEXT, original_path TEXT, ingested_at TIMESTAMPTZ, discarded_at TIMESTAMPTZ)")
            connection.execute("INSERT INTO annotation_sets VALUES(%s,%s,%s)", (annotation_id, dataset_id, created))
            connection.execute("INSERT INTO annotation_set_assets VALUES(%s,%s)", (annotation_id, digest))
            for scope, content, name, ingested, discarded in [
                (dataset_id, digest, "old.png", created - timedelta(days=1), created),
                (dataset_id, digest, "representative.png", created - timedelta(days=1), None),
                (dataset_id, other_digest, "old.png", created - timedelta(days=1), None),
                (dataset_id, digest, "later.png", created + timedelta(days=1), None),
                (other_dataset, digest, "foreign.png", created - timedelta(days=1), None),
            ]:
                connection.execute("INSERT INTO image_aliases VALUES(%s,%s,%s,NULL,%s,%s)", (scope, content, name, ingested, discarded))
        rows = annotation_reference_rows(pool, dataset_id, annotation_id)
        resolved, ambiguous = resolve_reference_rows({"old.png", "representative.png", "later.png", "foreign.png"}, rows)
        assert resolved == {"old.png": digest.hex(), "representative.png": digest.hex()}
        assert not ambiguous


@pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="Requires PostgreSQL")
def test_update_plan_preserves_null_characters() -> None:
    dataset_id, update_id = uuid4(), uuid4()
    payload = {"label": "before\u0000after"}
    with ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=1) as pool:
        with pool.connection() as connection:
            connection.execute("CREATE TEMP TABLE datasets (dataset_id UUID, working_generation INT, "
                               "working_revert_version TEXT, working_content_revision INT)")
            connection.execute("CREATE TEMP TABLE workspace_updates (update_id UUID, dataset_id UUID, "
                               "payload JSON, completed BOOLEAN DEFAULT FALSE)")
            connection.execute("INSERT INTO datasets VALUES (%s, 0, NULL, 0)", (dataset_id,))
        store_update(pool, update_id, dataset_id, payload, 0, 0)
        result = read_update(pool, update_id, dataset_id)
        assert result is not None
        assert result["payload"] == payload


@pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="Requires PostgreSQL")
def test_workspace_copy_preserves_identities_and_batches_triggers() -> None:
    import json
    from psycopg import sql
    from storage_api.db.revert import replace_workspace
    from storage_api.revert_models import RevertLabel, RevertMember

    with ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=1) as pool:
        with pool.connection() as connection:
            for name in ("datasets", "image_aliases", "annotation_sets", "annotation_set_assets",
                         "cvat_tasks", "cvat_task_assets", "cvat_job_sync"):
                connection.execute(sql.SQL("CREATE TEMP TABLE {} (LIKE public.{} INCLUDING DEFAULTS)").format(
                    sql.Identifier(name), sql.Identifier(name)))
            dataset_id = connection.execute("SELECT dataset_id FROM public.annotation_sets LIMIT 1").fetchone()[0]
            connection.execute("INSERT INTO datasets SELECT * FROM public.datasets WHERE dataset_id=%s", (dataset_id,))
            connection.execute("INSERT INTO image_aliases SELECT * FROM public.image_aliases WHERE dataset_id=%s LIMIT 2", (dataset_id,))
            connection.execute("INSERT INTO annotation_sets SELECT * FROM public.annotation_sets WHERE dataset_id=%s LIMIT 1", (dataset_id,))
            annotation_id = connection.execute("SELECT annotation_set_id FROM annotation_sets").fetchone()[0]
            rows = connection.execute("SELECT alias_id,content_sha256,source_system,original_name,original_path,attrs,ingested_at,asset_id FROM image_aliases").fetchall()
            assert len(rows) == 2
            connection.execute("CREATE TEMP SEQUENCE copy_calls")
            connection.execute("CREATE FUNCTION pg_temp.count_copy() RETURNS trigger LANGUAGE plpgsql AS $$ "
                               "BEGIN PERFORM nextval('pg_temp.copy_calls'); RETURN NULL; END $$")
            for name in ("image_aliases", "annotation_set_assets"):
                connection.execute(sql.SQL("CREATE TRIGGER count_copy AFTER INSERT ON {} FOR EACH STATEMENT "
                                           "EXECUTE FUNCTION pg_temp.count_copy()").format(sql.Identifier(name)))
        members = [RevertMember(alias_id=row[0], content_sha256=bytes(row[1]), source_system=row[2],
            original_name=row[3], original_path=row[4], attrs_json=json.dumps(row[5]), split="train",
            ingested_at=row[6], annotation_set_ids=[annotation_id]) for row in rows]
        replace_workspace(pool, dataset_id, "@update/test", members,
                          [RevertLabel(annotation_set_id=annotation_id, review_status="accepted", metadata={})], "test")
        with pool.connection() as connection:
            assert connection.execute("SELECT last_value FROM copy_calls").fetchone()[0] == 2
            active = connection.execute("SELECT content_sha256,asset_id FROM image_aliases WHERE discarded_at IS NULL").fetchall()
            assert {(bytes(digest), identity) for digest, identity in active} == {(bytes(row[1]), row[7]) for row in rows}
            assert connection.execute("SELECT count(*) FROM annotation_set_assets").fetchone()[0] == 2
