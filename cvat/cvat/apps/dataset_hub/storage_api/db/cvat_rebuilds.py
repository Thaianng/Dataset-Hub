"""Recover replacements independently from native task and upload requests."""

from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Json

from storage_api.database import DatabaseConnector
from storage_api.cvat_rebuild_models import TaskReplacement


def pending(database: DatabaseConnector, dataset_id: UUID, operation_key: str) -> list[TaskReplacement]:
    with database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("SELECT * FROM cvat_task_rebuilds WHERE dataset_id=%s AND operation_key=%s AND phase!='complete' ORDER BY source_task_id",
            (dataset_id, operation_key)).fetchall()
    return [TaskReplacement.model_validate(row) for row in rows]


def previous(database: DatabaseConnector, task_id: int) -> TaskReplacement | None:
    with database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("""SELECT * FROM cvat_task_rebuilds WHERE phase='complete'
            AND (target_task_id=%s OR (source_task_id=%s AND target_task_id IS NULL))
            ORDER BY created_at DESC LIMIT 1""", (task_id, task_id)).fetchone()
    return TaskReplacement.model_validate(row) if row else None


def superseded(database: DatabaseConnector, dataset_id: UUID) -> set[int]:
    with database.comparison_connection() as connection:
        rows = connection.execute("SELECT source_task_id FROM cvat_task_rebuilds WHERE dataset_id=%s AND target_task_id IS NOT NULL AND phase IN ('active','complete')",
            (dataset_id,)).fetchall()
    return {row[0] for row in rows}


def save(database: DatabaseConnector, replacement: TaskReplacement) -> None:
    with database.comparison_connection() as connection:
        connection.execute("""INSERT INTO cvat_task_rebuilds(operation_key,dataset_id,source_task_id,target_task_id,request_id,config,hashes,phase)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(operation_key,source_task_id)
            DO UPDATE SET target_task_id=EXCLUDED.target_task_id,request_id=EXCLUDED.request_id,
                config=EXCLUDED.config,phase=EXCLUDED.phase""",
            (replacement.operation_key, replacement.dataset_id, replacement.source_task_id, replacement.target_task_id,
                replacement.request_id, Json(replacement.config.model_dump(mode="json")), replacement.hashes, replacement.phase))


def activate(database: DatabaseConnector, replacement: TaskReplacement, actor: str) -> None:
    with database.comparison_connection() as connection:
        connection.execute("UPDATE cvat_tasks SET archived=TRUE WHERE task_id=%s", (replacement.source_task_id,))
        if replacement.target_task_id is not None:
            connection.execute("""INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,label_tasks,request_id,ready)
                SELECT %s,dataset_id,task,title,%s,label_tasks,%s,FALSE FROM cvat_tasks WHERE task_id=%s
                ON CONFLICT(task_id) DO NOTHING""",
                (replacement.target_task_id, actor, replacement.request_id, replacement.source_task_id))
            with connection.cursor() as cursor:
                cursor.executemany("INSERT INTO cvat_task_assets(task_id,content_sha256,page_order) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
                    [(replacement.target_task_id, bytes.fromhex(digest), index) for index, digest in enumerate(replacement.config.catalogue)])
