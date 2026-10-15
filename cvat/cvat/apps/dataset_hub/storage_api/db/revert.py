"""Persist resumable reverts and atomically replace mutable membership and labels."""

import json
from uuid import UUID, uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from storage_api.errors import ConflictError
from storage_api.revert_models import RevertLabel, RevertMember, WorkingState
from storage_api.task_contracts import CVAT_FORMATS


def working_state(pool: ConnectionPool, dataset_id: UUID) -> WorkingState:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT working_base_version AS base_version, working_revert_version AS reverting_to, "
            "working_generation AS generation FROM datasets WHERE dataset_id=%s", (dataset_id,)).fetchone()
    return WorkingState.model_validate(row)


def begin_revert(pool: ConnectionPool, dataset_id: UUID, version: str, generation: int) -> None:
    with pool.connection() as connection:
        row = connection.execute("SELECT working_generation, working_revert_version FROM datasets WHERE dataset_id=%s FOR UPDATE", (dataset_id,)).fetchone()
        if row[0] != generation or row[1] not in (None, version):
            raise ConflictError("Workspace changed or another revert is unfinished; refresh and resume the indicated version")
        connection.execute("UPDATE datasets SET working_revert_version=%s WHERE dataset_id=%s", (version, dataset_id))


def replace_workspace(pool: ConnectionPool, dataset_id: UUID, version: str, members: list[RevertMember], labels: list[RevertLabel], actor: str) -> None:
    operation = uuid4()
    with pool.connection() as connection:
        connection.execute("SELECT set_config('dataset_hub.reverting', 'on', true)")
        connection.execute("SELECT dataset_id FROM datasets WHERE dataset_id=%s FOR UPDATE", (dataset_id,))
        # Preserve ingest references and historical aliases while replacing the working set.
        connection.execute("UPDATE image_aliases SET discarded_at=clock_timestamp() WHERE dataset_id=%s AND discarded_at IS NULL", (dataset_id,))
        identities: dict[UUID, UUID] = dict(connection.execute("SELECT alias_id, asset_id FROM image_aliases WHERE alias_id=ANY(%s)",
            ([member.alias_id for member in members],)).fetchall())
        # COPY fires statement-level readiness triggers once for the whole batch.
        with connection.cursor().copy("""COPY image_aliases(alias_id, content_sha256, dataset_id, source_system,
                original_name, original_path, landing_key, batch_id, attrs, ingested_at, ingest_date, asset_id)
                FROM STDIN""") as copy:
            for member in members:
                copy.write_row((uuid4(), member.content_sha256, dataset_id, member.source_system, member.original_name,
                 member.original_path, f"version-revert/{operation}/{member.alias_id}", str(operation),
                 Jsonb({**json.loads(member.attrs_json), "split": member.split}), member.ingested_at, member.ingested_at.date(), identities[member.alias_id]))
        connection.execute("UPDATE annotation_sets SET discarded_at=clock_timestamp() WHERE dataset_id=%s AND discarded_at IS NULL", (dataset_id,))
        for label in labels:
            identifier = uuid4()
            connection.execute("""INSERT INTO annotation_sets(annotation_set_id, dataset_id, content_sha256, task,
                schema_version, annotation_format, media_type, source_system, original_name, original_path,
                landing_key, created_by, metadata, review_status, record_count, asset_reference_count)
                SELECT %s, dataset_id, content_sha256, task, schema_version, annotation_format, media_type,
                    %s, original_name, original_path, %s, %s, %s, %s, record_count, %s
                FROM annotation_sets WHERE annotation_set_id=%s AND dataset_id=%s""",
                (identifier, "workspace-update" if version.startswith("@update/") else "version-revert", f"version-revert/{operation}/{identifier}", actor,
                 Jsonb({**label.metadata, "reverted_from_version": version, "reverted_from_annotation_set": str(label.annotation_set_id)}),
                 label.review_status, sum(label.annotation_set_id in member.annotation_set_ids for member in members), label.annotation_set_id, dataset_id))
            connection.execute("""INSERT INTO annotation_reference_aliases(annotation_set_id,original_path,original_name,content_sha256)
                SELECT %s,original_path,original_name,content_sha256 FROM annotation_reference_aliases
                WHERE annotation_set_id=%s""", (identifier, label.annotation_set_id))
            with connection.cursor().copy("COPY annotation_set_assets(annotation_set_id, asset_index, content_sha256) FROM STDIN") as copy:
                for index, member in enumerate(member for member in members if label.annotation_set_id in member.annotation_set_ids):
                    copy.write_row((identifier, index, member.content_sha256))
        connection.execute("""UPDATE cvat_tasks t SET label_tasks=ARRAY(
            SELECT DISTINCT s.task FROM annotation_sets s
            JOIN annotation_set_assets sa USING(annotation_set_id)
            JOIN cvat_task_assets ca ON ca.content_sha256=sa.content_sha256 AND ca.task_id=t.task_id
            WHERE s.dataset_id=t.dataset_id AND s.discarded_at IS NULL AND s.task=ANY(%s)
            UNION SELECT task FROM unnest(t.label_tasks) AS scopes(task) WHERE task=ANY(%s))
            WHERE t.dataset_id=%s""", (list(CVAT_FORMATS), list(CVAT_FORMATS), dataset_id))
        connection.execute("DELETE FROM cvat_job_sync WHERE task_id IN (SELECT task_id FROM cvat_tasks WHERE dataset_id=%s)", (dataset_id,))
        connection.execute("""UPDATE cvat_tasks t SET archived=EXISTS (
            SELECT 1 FROM cvat_task_rebuilds r WHERE r.source_task_id=t.task_id
                AND r.target_task_id IS NOT NULL AND r.phase IN ('active','complete')) OR NOT EXISTS (
            SELECT 1 FROM cvat_task_assets a WHERE a.task_id=t.task_id AND a.content_sha256=ANY(%s)),
            sync_revision=NULL WHERE dataset_id=%s""", ([member.content_sha256 for member in members], dataset_id))


def finish_revert(pool: ConnectionPool, dataset_id: UUID, version: str, actor_id: UUID) -> WorkingState:
    with pool.connection() as connection:
        connection.execute("UPDATE datasets SET working_base_version=%s, working_revert_version=NULL, "
            "working_generation=working_generation+1 WHERE dataset_id=%s", (version, dataset_id))
        connection.execute("INSERT INTO audit_log(actor_id, action, dataset_id, detail) VALUES (%s,%s,%s,%s)",
            (actor_id, "dataset.reverted", dataset_id, Jsonb({"version": version, "history_preserved": True})))
    return working_state(pool, dataset_id)
