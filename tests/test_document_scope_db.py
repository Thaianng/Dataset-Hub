"""A native page checkpoint must not supersede shared document truth."""

from uuid import uuid4

import psycopg
from psycopg import sql
from storage_api.db.annotations import EFFECTIVE_ANNOTATION_SET_CONDITION
from storage_api.settings import load_settings


def test_page_checkpoint_keeps_document_kie_effective() -> None:
    schema = "document_scope_" + uuid4().hex
    with psycopg.connect(load_settings().database_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            connection.execute("""CREATE TABLE annotation_sets(annotation_set_id integer PRIMARY KEY,
                dataset_id integer, task text, source_system text, metadata jsonb, supersedes integer,
                annotation_format text NOT NULL DEFAULT 'coco',
                discarded_at timestamptz, created_at timestamptz);
                CREATE TABLE annotation_set_assets(annotation_set_id integer, content_sha256 bytea);
                INSERT INTO annotation_sets(annotation_set_id,dataset_id,task,source_system,metadata,supersedes,discarded_at,created_at) VALUES
                (1,1,'key-information-extraction','upload','{"label_scope":"document"}',NULL,NULL,'2026-01-01'),
                (2,1,'key-information-extraction','upload','{}',NULL,NULL,'2026-01-01'),
                (3,1,'key-information-extraction','cvat','{"cvat_job_id":1}',NULL,NULL,'2026-01-02');
                INSERT INTO annotation_set_assets VALUES(1,'image'),(2,'image'),(3,'image');""")
            condition = EFFECTIVE_ANNOTATION_SET_CONDITION.format(alias="s", asset="member.content_sha256")
            rows = connection.execute(f"""SELECT s.annotation_set_id FROM annotation_sets s
                JOIN annotation_set_assets member USING(annotation_set_id)
                WHERE {condition} ORDER BY s.annotation_set_id""").fetchall()
            assert rows == [(1,), (3,)]
        finally:
            connection.execute("RESET search_path")
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
