"""Read image membership and active label pointers for the dataset workspace."""

from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict

from storage_api.db.annotations import (
    ACTIVE_ANNOTATION_SET_CONDITION,
    EFFECTIVE_ANNOTATION_SET_CONDITION,
    active_annotation_set_condition,
    effective_annotation_set_condition,
)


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
                    AND {EFFECTIVE_ANNOTATION_SET_CONDITION.format(alias='s', asset='a.content_sha256')}) AS annotation_set_ids,
                ARRAY(SELECT t.task_id FROM cvat_tasks t JOIN cvat_task_assets ta USING(task_id)
                    WHERE t.dataset_id = a.dataset_id AND ta.content_sha256 = a.content_sha256 AND t.ready AND NOT t.archived) AS task_ids
            FROM image_aliases a WHERE a.dataset_id = %s AND a.content_sha256 = ANY(%s)
                AND a.superseded_by IS NULL AND a.discarded_at IS NULL
            GROUP BY a.dataset_id, a.content_sha256
        """, (dataset_id, [bytes.fromhex(value) for value in hashes])).fetchall()
    return [WorkspaceAsset.model_validate(row) for row in rows]


def random_assets(connection: Connection, dataset_id: UUID, count: int, seed: int, labeled_only: bool) -> list[dict[str, Any]]:
    """Images in an order fixed by the seed, with the label sets of the workspace selection above.

    The order is computed first and label sets are looked up row by row until enough images qualify,
    so a sample of a large dataset does not evaluate the labels of every image.
    """
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(f"""
            SELECT encode(o.content_sha256, 'hex') AS content_sha256, o.original_name, o.original_path,
                o.mime, o.size_bytes, o.s3_bucket, o.s3_key, l.annotation_set_ids
            FROM (SELECT a.content_sha256, a.original_name, a.original_path, b.mime, b.size_bytes, b.s3_bucket, b.s3_key,
                    md5(encode(a.content_sha256, 'hex') || %(seed)s::text) AS position
                FROM (SELECT DISTINCT ON (content_sha256) content_sha256, original_name, original_path FROM image_aliases
                    WHERE dataset_id = %(dataset)s AND discarded_at IS NULL AND superseded_by IS NULL
                    ORDER BY content_sha256, ingested_at DESC, alias_id DESC) a
                JOIN blobs b USING(content_sha256) WHERE b.status = 'active' ORDER BY position) o
            CROSS JOIN LATERAL (SELECT ARRAY(SELECT DISTINCT s.annotation_set_id FROM annotation_sets s
                JOIN annotation_set_assets sa USING(annotation_set_id)
                WHERE s.dataset_id = %(dataset)s AND sa.content_sha256 = o.content_sha256
                AND s.review_status IN ('accepted', 'pending')
                AND {ACTIVE_ANNOTATION_SET_CONDITION.format(alias='s')}
                AND {EFFECTIVE_ANNOTATION_SET_CONDITION.format(alias='s', asset='o.content_sha256')}) AS annotation_set_ids) l
            WHERE NOT %(labeled)s OR cardinality(l.annotation_set_ids) > 0
            ORDER BY o.position LIMIT %(count)s
        """, {"dataset": dataset_id, "seed": seed, "labeled": labeled_only, "count": count}).fetchall()


# The workspace selection above, evaluated as if every annotation set created after %(at)s did not exist yet.
_HANDOFF_ACTIVE = active_annotation_set_condition("{alias}.created_at <= %(at)s")
_HANDOFF_EFFECTIVE = effective_annotation_set_condition(_HANDOFF_ACTIVE)


def handoff_annotation_set_ids(pool: ConnectionPool, dataset_id: UUID, content_hash: str, at: datetime) -> list[UUID]:
    """The working labels an image had at `at`: what a CVAT task created then was handed to annotate.

    CVAT checkpoints and later imports do not exist yet at that time, so the prelabel they shadow now is selected.
    Never server-prepared: the generic plan of these nested anti-joins took ~12 s per call on production data
    (2026-12-01) against ~3 ms for the plan built from the actual dataset and time.
    """
    with pool.connection() as connection:
        rows = connection.execute(f"""
            SELECT DISTINCT s.annotation_set_id FROM annotation_sets s
            JOIN annotation_set_assets sa USING(annotation_set_id)
            WHERE s.dataset_id = %(dataset)s AND sa.content_sha256 = %(asset)s
                AND s.review_status IN ('accepted', 'pending')
                AND {_HANDOFF_ACTIVE.format(alias='s')}
                AND {_HANDOFF_EFFECTIVE.format(alias='s', asset='sa.content_sha256')}
            ORDER BY s.annotation_set_id
        """, {"dataset": dataset_id, "asset": bytes.fromhex(content_hash), "at": at}, prepare=False).fetchall()
    return [row[0] for row in rows]


def annotation_contains_asset(pool: ConnectionPool, dataset_id: UUID, annotation_set_id: UUID, content_hash: str) -> bool:
    with pool.connection() as connection:
        return connection.execute("""SELECT EXISTS (
            SELECT 1 FROM annotation_sets s JOIN annotation_set_assets sa USING(annotation_set_id)
            WHERE s.dataset_id = %s AND s.annotation_set_id = %s AND sa.content_sha256 = %s
                AND NOT (s.metadata @> '{"cvat_pending_snapshot":true}'::jsonb)
        )""", (dataset_id, annotation_set_id, bytes.fromhex(content_hash))).fetchone()[0]
