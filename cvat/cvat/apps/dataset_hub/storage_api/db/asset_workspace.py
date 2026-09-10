"""Read image membership and active label pointers for the dataset workspace."""

from uuid import UUID

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict

from storage_api.db.annotations import ACTIVE_ANNOTATION_SET_CONDITION


class WorkspaceAsset(BaseModel):
    model_config = ConfigDict(frozen=True)
    content_sha256: str
    references: list[str]
    annotation_set_ids: list[UUID]
    task_ids: list[int]


def workspace_assets(pool: ConnectionPool, dataset_id: UUID, hashes: list[str]) -> list[WorkspaceAsset]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(f"""
            SELECT encode(a.content_sha256, 'hex') AS content_sha256,
                array_agg(DISTINCT a.original_name) || array_remove(array_agg(DISTINCT a.original_path), NULL) AS references,
                ARRAY(SELECT DISTINCT s.annotation_set_id FROM annotation_sets s
                    JOIN annotation_set_assets sa USING(annotation_set_id)
                    WHERE s.dataset_id = a.dataset_id AND sa.content_sha256 = a.content_sha256
                    AND s.review_status IN ('accepted', 'pending')
                    AND {ACTIVE_ANNOTATION_SET_CONDITION.format(alias='s')}
                    AND (s.source_system = 'cvat' OR NOT EXISTS (
                        SELECT 1 FROM cvat_job_sync js JOIN cvat_tasks ct USING(task_id)
                        WHERE ct.dataset_id = s.dataset_id AND ct.task = s.task
                        AND a.content_sha256 = ANY(js.assets)))) AS annotation_set_ids,
                ARRAY(SELECT t.task_id FROM cvat_tasks t JOIN cvat_task_assets ta USING(task_id)
                    WHERE t.dataset_id = a.dataset_id AND ta.content_sha256 = a.content_sha256 AND t.ready AND NOT t.archived) AS task_ids
            FROM image_aliases a WHERE a.dataset_id = %s AND a.content_sha256 = ANY(%s)
                AND a.superseded_by IS NULL AND a.discarded_at IS NULL
            GROUP BY a.dataset_id, a.content_sha256
        """, (dataset_id, [bytes.fromhex(value) for value in hashes])).fetchall()
    return [WorkspaceAsset.model_validate(row) for row in rows]


def annotation_contains_asset(pool: ConnectionPool, dataset_id: UUID, annotation_set_id: UUID, content_hash: str) -> bool:
    with pool.connection() as connection:
        return connection.execute("""SELECT EXISTS (
            SELECT 1 FROM annotation_sets s JOIN annotation_set_assets sa USING(annotation_set_id)
            WHERE s.dataset_id = %s AND s.annotation_set_id = %s AND sa.content_sha256 = %s
        )""", (dataset_id, annotation_set_id, bytes.fromhex(content_hash))).fetchone()[0]
