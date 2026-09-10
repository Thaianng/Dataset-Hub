"""Persistent CVAT task membership and upload state."""

from datetime import datetime
from uuid import UUID
from typing import Literal

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict


class CVATTaskRow(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    task_id: int
    project_id: int | None
    dataset_id: UUID
    task: str
    title: str
    created_by: str
    created_at: datetime
    request_id: str | None
    ready: bool
    last_annotation_set_id: UUID | None
    sync_revision: str | None
    sync_error: str | None
    synced_at: datetime | None


class CVATJobSync(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    job_id: int
    revision: str
    approved: bool
    annotation_set_id: UUID


def sync_datasets(pool: ConnectionPool) -> list[UUID]:
    with pool.connection() as connection:
        rows = connection.execute("SELECT DISTINCT dataset_id FROM cvat_tasks WHERE ready AND NOT archived AND NOT EXISTS (SELECT 1 FROM datasets d WHERE d.dataset_id=cvat_tasks.dataset_id AND d.working_revert_version IS NOT NULL) ORDER BY dataset_id").fetchall()
    return [row[0] for row in rows]


def task_dataset(pool: ConnectionPool, task_id: int) -> UUID | None:
    with pool.connection() as connection:
        row = connection.execute("SELECT dataset_id FROM cvat_tasks WHERE task_id=%s", (task_id,)).fetchone()
    return row[0] if row else None


def review_counts(pool: ConnectionPool, dataset_id: UUID) -> tuple[int, int]:
    with pool.connection() as connection:
        row = connection.execute("""
            SELECT count(*), count(*) FILTER (WHERE EXISTS (
                SELECT 1 FROM cvat_job_sync js JOIN cvat_tasks ct USING(task_id)
                WHERE ct.dataset_id=%s AND a.content_sha256=ANY(js.assets)
                GROUP BY ct.dataset_id HAVING bool_and(js.approved)
            )) FROM (SELECT DISTINCT content_sha256 FROM image_aliases
                WHERE dataset_id=%s AND superseded_by IS NULL AND discarded_at IS NULL) a
        """, (dataset_id, dataset_id)).fetchone()
    return row[0], row[1]


def job_sync(pool: ConnectionPool, task_id: int) -> list[CVATJobSync]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("SELECT * FROM cvat_job_sync WHERE task_id = %s", (task_id,)).fetchall()
    return [CVATJobSync.model_validate(row) for row in rows]


def finish_job_sync(pool: ConnectionPool, job_id: int, task_id: int, revision: str, approved: bool, annotation_set_id: UUID, assets: list[bytes]) -> None:
    with pool.connection() as connection:
        connection.execute("""
            INSERT INTO cvat_job_sync(job_id, task_id, revision, approved, annotation_set_id, assets)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (job_id) DO UPDATE SET revision=EXCLUDED.revision,
                approved=EXCLUDED.approved, annotation_set_id=EXCLUDED.annotation_set_id,
                assets=EXCLUDED.assets, synced_at=now()
        """, (job_id, task_id, revision, approved, annotation_set_id, assets))


def finish_sync(pool: ConnectionPool, task_id: int, revision: str) -> None:
    with pool.connection() as connection:
        connection.execute("UPDATE cvat_tasks SET sync_revision=%s, sync_error=NULL, synced_at=now() WHERE task_id=%s", (revision, task_id))


def fail_sync(pool: ConnectionPool, task_id: int, error: str) -> None:
    with pool.connection() as connection:
        connection.execute("UPDATE cvat_tasks SET sync_error=%s WHERE task_id=%s", (error, task_id))


class CVATTaskAccess(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    task_id: int
    role: Literal["admin", "editor", "viewer", "archived"] | None


class CVATProjectRow(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    dataset_id: UUID
    project_id: int


class CVATProjectAccess(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    project_id: int
    role: Literal["admin", "editor", "viewer"] | None


def project_access(pool: ConnectionPool, user_id: UUID) -> list[CVATProjectAccess]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""
            SELECT p.project_id, CASE WHEN u.is_admin THEN 'admin'
                WHEN d.owner_id = u.user_id THEN 'editor' ELSE m.role END AS role
            FROM cvat_projects p JOIN datasets d USING (dataset_id)
            JOIN users u ON u.user_id = %s AND u.disabled_at IS NULL
            LEFT JOIN dataset_members m ON m.dataset_id = d.dataset_id AND m.user_id = u.user_id
        """, (user_id,)).fetchall()
    return [CVATProjectAccess.model_validate(row) for row in rows]


def project(pool: ConnectionPool, dataset_id: UUID) -> CVATProjectRow | None:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT * FROM cvat_projects WHERE dataset_id = %s", (dataset_id,)).fetchone()
    return CVATProjectRow.model_validate(row) if row else None


def create_project(pool: ConnectionPool, dataset_id: UUID, project_id: int) -> CVATProjectRow:
    with pool.connection() as connection:
        connection.execute("INSERT INTO cvat_projects(dataset_id, project_id) VALUES (%s, %s)", (dataset_id, project_id))
    return CVATProjectRow(dataset_id=dataset_id, project_id=project_id)


def task_access(pool: ConnectionPool, user_id: UUID) -> list[CVATTaskAccess]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""
            SELECT t.task_id, CASE
                WHEN t.archived THEN CASE WHEN u.is_admin OR d.owner_id=u.user_id OR m.role IS NOT NULL THEN 'archived' ELSE NULL END
                WHEN d.working_revert_version IS NOT NULL THEN CASE WHEN u.is_admin OR d.owner_id=u.user_id OR m.role IS NOT NULL THEN 'viewer' ELSE NULL END
                WHEN u.is_admin THEN 'admin'
                WHEN NOT t.ready AND (d.owner_id = u.user_id OR m.role IS NOT NULL) THEN 'viewer'
                WHEN d.owner_id = u.user_id THEN 'editor'
                ELSE m.role END AS role
            FROM cvat_tasks t JOIN datasets d USING (dataset_id)
            JOIN users u ON u.user_id = %s AND u.disabled_at IS NULL
            LEFT JOIN dataset_members m ON m.dataset_id = d.dataset_id AND m.user_id = u.user_id
            ORDER BY t.task_id
        """, (user_id,)).fetchall()
    return [CVATTaskAccess.model_validate(row) for row in rows]


def list_tasks(pool: ConnectionPool, dataset_id: UUID) -> list[CVATTaskRow]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("SELECT t.*, p.project_id FROM cvat_tasks t LEFT JOIN cvat_projects p USING(dataset_id) WHERE t.dataset_id = %s AND NOT t.archived ORDER BY task_id", (dataset_id,)).fetchall()
    return [CVATTaskRow.model_validate(row) for row in rows]


def pending_assets(pool: ConnectionPool, dataset_id: UUID, task: str, limit: int) -> list[bytes]:
    with pool.connection() as connection:
        rows = connection.execute("""
            SELECT DISTINCT a.content_sha256 FROM image_aliases a
            WHERE a.dataset_id = %s AND a.superseded_by IS NULL AND a.discarded_at IS NULL
              AND NOT EXISTS (
                SELECT 1 FROM cvat_task_assets ca JOIN cvat_tasks t USING(task_id)
                WHERE t.dataset_id = a.dataset_id AND t.task = %s AND NOT t.archived AND ca.content_sha256 = a.content_sha256
              ) ORDER BY a.content_sha256 LIMIT %s
        """, (dataset_id, task, limit)).fetchall()
    return [row[0] for row in rows]


def create_task(pool: ConnectionPool, task_id: int, dataset_id: UUID, task: str, title: str, actor: str, hashes: list[bytes]) -> None:
    with pool.connection() as connection:
        connection.execute("INSERT INTO cvat_tasks(task_id, dataset_id, task, title, created_by) VALUES (%s,%s,%s,%s,%s)", (task_id, dataset_id, task, title, actor))
        with connection.cursor() as cursor:
            cursor.executemany("INSERT INTO cvat_task_assets(task_id, content_sha256) VALUES (%s,%s)", [(task_id, value) for value in hashes])


def task_assets(pool: ConnectionPool, task_id: int) -> list[bytes]:
    with pool.connection() as connection:
        rows = connection.execute("SELECT content_sha256 FROM cvat_task_assets WHERE task_id = %s ORDER BY content_sha256", (task_id,)).fetchall()
    return [row[0] for row in rows]


def set_request(pool: ConnectionPool, task_id: int, request_id: str) -> None:
    with pool.connection() as connection:
        connection.execute("UPDATE cvat_tasks SET request_id = %s WHERE task_id = %s", (request_id, task_id))


def finish_upload(pool: ConnectionPool, task_id: int) -> None:
    with pool.connection() as connection:
        connection.execute("UPDATE cvat_tasks SET ready = TRUE WHERE task_id = %s", (task_id,))


def finish_checkpoint(pool: ConnectionPool, task_id: int, annotation_set_id: UUID) -> None:
    with pool.connection() as connection:
        connection.execute("UPDATE cvat_tasks SET last_annotation_set_id = %s WHERE task_id = %s", (annotation_set_id, task_id))


def user_id(pool: ConnectionPool, user_id: UUID) -> int | None:
    with pool.connection() as connection:
        row = connection.execute("SELECT cvat_user_id FROM users WHERE user_id = %s AND disabled_at IS NULL", (user_id,)).fetchone()
    return row[0] if row else None


def revert_tasks(pool: ConnectionPool, dataset_id: UUID) -> list[CVATTaskRow]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("SELECT t.*, p.project_id FROM cvat_tasks t LEFT JOIN cvat_projects p USING(dataset_id) WHERE t.dataset_id=%s ORDER BY task_id", (dataset_id,)).fetchall()
    return [CVATTaskRow.model_validate(row) for row in rows]
