"""Persistent CVAT task membership and upload state."""

from datetime import datetime
from uuid import UUID
from typing import Literal, TypedDict

from psycopg.rows import dict_row
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict

from storage_api.errors import ConflictError
from storage_api.task_contracts import CVAT_FORMATS


DOCUMENT_KEY = """CASE
    WHEN a.attrs->'custom_source'->>'document_id' IS NOT NULL
        THEN 'custom:' || (a.attrs->'custom_source'->>'document_id')
    WHEN a.attrs->>'source_pdf' IS NOT NULL
        THEN 'pdf:' || COALESCE(a.attrs->>'source_pdf_key', a.attrs->>'source_pdf')
    END"""


class CVATTaskRow(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    task_id: int
    project_id: int | None
    dataset_id: UUID
    task: str
    label_tasks: list[str]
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


class CVATJobCheckpoint(CVATJobSync):
    assets: list[bytes]
    annotation_set_ids: list[UUID]


def publish_checkpoints(connection: Connection, task_id: int, revision: str, entries: list[CVATJobCheckpoint], retired: list[int]) -> None:
    """Publish all changed jobs together so a partition never exposes missing or duplicate labels."""
    # Runs under the shared job lock: skip the retired-job writes when no job was retired.
    if retired:
        connection.execute("DELETE FROM cvat_job_sync WHERE task_id=%s AND job_id=ANY(%s)", (task_id, retired))
        connection.execute("""UPDATE annotation_sets SET metadata=metadata || '{"cvat_retired_snapshot":true}'::jsonb
            WHERE source_system='cvat' AND metadata->>'cvat_task_id'=%s
            AND metadata->>'cvat_job_id'=ANY(%s)""", (str(task_id), [str(job_id) for job_id in retired]))
    for entry in entries:
        connection.execute("UPDATE annotation_sets SET discarded_at=NULL, metadata=metadata-'cvat_pending_snapshot' WHERE annotation_set_id=ANY(%s)", (entry.annotation_set_ids,))
        connection.execute("""INSERT INTO cvat_job_sync(job_id,task_id,revision,approved,annotation_set_id,assets)
            VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(job_id) DO UPDATE SET revision=EXCLUDED.revision,
            approved=EXCLUDED.approved,annotation_set_id=EXCLUDED.annotation_set_id,assets=EXCLUDED.assets,synced_at=now()""",
            (entry.job_id, task_id, entry.revision, entry.approved, entry.annotation_set_id, entry.assets))
    connection.execute("""UPDATE cvat_tasks SET sync_revision=%s,sync_error=NULL,synced_at=now(),
        last_annotation_set_id=COALESCE(%s,last_annotation_set_id),
        label_tasks=ARRAY(SELECT DISTINCT s.task FROM annotation_sets s
            WHERE s.dataset_id=cvat_tasks.dataset_id AND s.source_system='cvat'
                AND s.metadata->>'cvat_task_id'=cvat_tasks.task_id::text AND s.discarded_at IS NULL AND s.task=ANY(%s)
            UNION SELECT task FROM unnest(cvat_tasks.label_tasks) AS scopes(task) WHERE task=ANY(%s)) WHERE task_id=%s""",
        (revision, entries[-1].annotation_set_id if entries else None, list(CVAT_FORMATS), list(CVAT_FORMATS), task_id))


class CVATTaskDataset(TypedDict):
    task_id: int
    dataset_id: UUID
    pretty_name: str


def sync_datasets(pool: ConnectionPool) -> list[UUID]:
    with pool.connection() as connection:
        rows = connection.execute("SELECT DISTINCT dataset_id FROM cvat_tasks WHERE NOT archived AND NOT EXISTS (SELECT 1 FROM datasets d WHERE d.dataset_id=cvat_tasks.dataset_id AND d.working_revert_version IS NOT NULL) ORDER BY dataset_id").fetchall()
    return [row[0] for row in rows]


def all_task_ids(pool: ConnectionPool) -> list[int]:
    with pool.connection() as connection:
        return managed_task_ids(connection)


def managed_task_ids(connection: Connection) -> list[int]:
    rows = connection.execute("SELECT task_id FROM cvat_tasks WHERE NOT archived ORDER BY task_id").fetchall()
    return [row[0] for row in rows]


def task_datasets(pool: ConnectionPool, task_ids: list[int]) -> dict[int, CVATTaskDataset]:
    if not task_ids:
        return {}
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                """SELECT t.task_id, t.dataset_id, d.pretty_name
                FROM cvat_tasks t JOIN datasets d USING(dataset_id)
                WHERE t.task_id = ANY(%s)""",
                (task_ids,),
            ).fetchall()
    return {row["task_id"]: CVATTaskDataset(**row) for row in rows}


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


def project_dataset(pool: ConnectionPool, project_id: int) -> UUID | None:
    with pool.connection() as connection:
        row = connection.execute("SELECT dataset_id FROM cvat_projects WHERE project_id=%s", (project_id,)).fetchone()
    return row[0] if row is not None else None


def create_project(pool: ConnectionPool, dataset_id: UUID, project_id: int) -> CVATProjectRow:
    with pool.connection() as connection:
        connection.execute("INSERT INTO cvat_projects(dataset_id, project_id) VALUES (%s, %s)", (dataset_id, project_id))
    return CVATProjectRow(dataset_id=dataset_id, project_id=project_id)


def delete_project_mapping(pool: ConnectionPool, dataset_id: UUID) -> bool:
    with pool.connection() as connection:
        row = connection.execute(
            "DELETE FROM cvat_projects WHERE dataset_id = %s RETURNING project_id",
            (dataset_id,),
        ).fetchone()
    return row is not None


def delete_task_mapping(pool: ConnectionPool, task_id: int) -> bool:
    with pool.connection() as connection:
        row = connection.execute(
            "DELETE FROM cvat_tasks WHERE task_id = %s RETURNING task_id",
            (task_id,),
        ).fetchone()
    return row is not None


def delete_assignment_mappings(pool: ConnectionPool, dataset_id: UUID) -> tuple[int, bool]:
    with pool.connection() as connection:
        deleted_tasks = connection.execute(
            "DELETE FROM cvat_tasks WHERE dataset_id = %s RETURNING task_id",
            (dataset_id,),
        ).fetchall()
        deleted_project = connection.execute(
            "DELETE FROM cvat_projects WHERE dataset_id = %s RETURNING project_id",
            (dataset_id,),
        ).fetchone()
    return len(deleted_tasks), deleted_project is not None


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


def _pending_unit_source(connection: Connection, dataset_id: UUID) -> str:
    """Collapse exact document copies while retaining distinct page positions."""
    source = f"""WITH aliases AS (
            SELECT a.alias_id,a.content_sha256,({DOCUMENT_KEY}) AS document,
                COALESCE((a.attrs->'custom_source'->>'page_index')::bigint,
                    (a.attrs->>'page_index')::bigint) AS page,
                a.original_name,
                EXISTS (SELECT 1 FROM cvat_task_assets ca JOIN cvat_tasks t USING(task_id)
                    WHERE t.dataset_id=a.dataset_id AND NOT t.archived
                        AND ca.content_sha256=a.content_sha256) AS assigned
            FROM image_aliases a WHERE a.dataset_id=%s
                AND a.superseded_by IS NULL AND a.discarded_at IS NULL
        ), document_pages AS (
            SELECT document,bool_and(page IS NOT NULL) AS indexed,
                jsonb_agg(DISTINCT jsonb_build_array(page,encode(content_sha256,'hex'))
                    ORDER BY jsonb_build_array(page,encode(content_sha256,'hex'))) AS signature
            FROM aliases WHERE document IS NOT NULL GROUP BY document
        ), documents AS (
            SELECT document,CASE WHEN indexed OR jsonb_array_length(signature)=1
                THEN min(document) OVER (PARTITION BY signature) ELSE document END AS canonical
            FROM document_pages
        ), pages AS (
            SELECT a.*,COALESCE(d.canonical,'img:' || encode(a.content_sha256,'hex')) AS unit
            FROM aliases a LEFT JOIN documents d USING(document)
        ), assets AS (
            SELECT DISTINCT ON (content_sha256) content_sha256,unit,page,original_name,assigned
            FROM pages ORDER BY content_sha256,(document IS NULL),alias_id
        ), units AS (
            SELECT unit,count(*) AS pages,bool_or(assigned) AS any_assigned,
                bool_and(assigned) AS all_assigned FROM assets GROUP BY unit
        ) """
    duplicate = connection.execute(source + """
            SELECT encode(content_sha256,'hex') FROM pages WHERE document IS NOT NULL
            GROUP BY content_sha256 HAVING count(DISTINCT unit)>1
                OR count(DISTINCT jsonb_build_array(page))>1
                OR count(DISTINCT original_name) FILTER (WHERE page IS NULL)>1
            LIMIT 1
    """, (dataset_id,)).fetchone()
    if duplicate:
        raise ConflictError(f"Cannot assign documents with identical page content: dataset_id={dataset_id}, "
            f"content_sha256={duplicate[0]}. Documents differ in content or page order, or repeat the image "
            "at different positions. Resolve these page identities before assignment; no task was created.")
    partial = connection.execute(source +
        "SELECT unit FROM units WHERE any_assigned AND NOT all_assigned LIMIT 1",
        (dataset_id,)).fetchone()
    if partial:
        raise ConflictError(f"Document is already partially assigned: dataset_id={dataset_id}, "
            f"document={partial[0]}. Reconcile its existing CVAT tasks before assigning the complete document.")
    return source


def pending_assets(pool: ConnectionPool, dataset_id: UUID, task: str, limit: int) -> list[bytes]:
    """Pack whole documents and standalone images up to the requested capacity."""
    with pool.connection() as connection:
        source = _pending_unit_source(connection, dataset_id)
        rows = connection.execute(source + """
            , packed AS (
                SELECT unit,sum(pages) OVER (ORDER BY unit) AS total,
                    row_number() OVER (ORDER BY unit) AS position
                FROM units WHERE NOT any_assigned
            )
            SELECT a.content_sha256 FROM assets a JOIN packed p USING(unit)
            WHERE p.total<=%s OR p.position=1
            ORDER BY a.unit,a.page,a.original_name,a.content_sha256
        """, (dataset_id, limit)).fetchall()
    return [row[0] for row in rows]


def pending_batches(pool: ConnectionPool, dataset_id: UUID, task: str, limit: int, count: int) -> list[list[bytes]]:
    """The next ``count`` results of ``pending_assets`` in order, as if each batch were assigned before the next.

    One pass over the dataset instead of one per batch: the unit query costs seconds on large datasets."""
    if count < 1:
        return []
    with pool.connection() as connection:
        source = _pending_unit_source(connection, dataset_id)
        rows = connection.execute(source + """
            SELECT a.content_sha256,a.unit FROM assets a JOIN units u USING(unit)
            WHERE NOT u.any_assigned ORDER BY a.unit,a.page,a.original_name,a.content_sha256
        """, (dataset_id,)).fetchall()
    units: list[tuple[str, list[bytes]]] = []
    for content_hash, unit in rows:
        if not units or units[-1][0] != unit:
            units.append((unit, []))
        units[-1][1].append(content_hash)
    batches: list[list[bytes]] = []
    position = 0
    while position < len(units) and len(batches) < count:
        # Whole units while they fit; an oversized first unit still forms a batch of its own.
        batch = list(units[position][1])
        position += 1
        while position < len(units) and len(batch) + len(units[position][1]) <= limit:
            batch.extend(units[position][1])
            position += 1
        batches.append(batch)
    return batches


def balanced_pending_assets(pool: ConnectionPool, dataset_id: UUID, task: str, remaining_jobs: int) -> list[bytes]:
    """Take an even share of remaining images or complete documents for one job."""
    if remaining_jobs < 1:
        raise ValueError(f"remaining_jobs must be positive: remaining_jobs={remaining_jobs}")
    with pool.connection() as connection:
        source = _pending_unit_source(connection, dataset_id)
        rows = connection.execute(source + """
            , pending AS (
                SELECT unit,row_number() OVER (ORDER BY unit) AS position,
                    count(*) OVER () AS unit_count FROM units WHERE NOT any_assigned
            )
            SELECT a.content_sha256 FROM assets a JOIN pending p USING(unit)
            WHERE p.position <= (p.unit_count + %s - 1) / %s
            ORDER BY a.unit,a.page,a.original_name,a.content_sha256
        """, (dataset_id, remaining_jobs, remaining_jobs)).fetchall()
    return [row[0] for row in rows]


def create_task(pool: ConnectionPool, task_id: int, dataset_id: UUID, task: str, title: str, actor: str, hashes: list[bytes], label_tasks: list[str]) -> None:
    with pool.connection() as connection:
        connection.execute("INSERT INTO cvat_tasks(task_id, dataset_id, task, title, created_by, label_tasks) VALUES (%s,%s,%s,%s,%s,%s)", (task_id, dataset_id, task, title, actor, label_tasks))
        with connection.cursor() as cursor:
            cursor.executemany("INSERT INTO cvat_task_assets(task_id, content_sha256, page_order) VALUES (%s,%s,%s)", [(task_id, value, index) for index, value in enumerate(hashes)])


def task_assets(pool: ConnectionPool, task_id: int) -> list[bytes]:
    with pool.connection() as connection:
        rows = connection.execute("SELECT content_sha256 FROM cvat_task_assets WHERE task_id = %s ORDER BY page_order NULLS LAST, content_sha256", (task_id,)).fetchall()
    return [row[0] for row in rows]


def set_request(pool: ConnectionPool, task_id: int, request_id: str) -> None:
    with pool.connection() as connection:
        connection.execute("UPDATE cvat_tasks SET request_id = %s WHERE task_id = %s", (request_id, task_id))


def clear_request(pool: ConnectionPool, task_id: int) -> None:
    with pool.connection() as connection:
        connection.execute("UPDATE cvat_tasks SET request_id = NULL WHERE task_id = %s AND NOT ready", (task_id,))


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


def label_aliases(pool: ConnectionPool, dataset_id: UUID) -> dict[str, str | None]:
    with pool.connection() as connection:
        rows = connection.execute("SELECT source_name, target_name FROM cvat_label_aliases WHERE dataset_id=%s",
            (dataset_id,)).fetchall()
    return {source: target for source, target in rows}


def replace_label_aliases(pool: ConnectionPool, dataset_id: UUID, aliases: dict[str, str | None], actor: str) -> None:
    with pool.connection() as connection, connection.transaction():
        connection.execute("DELETE FROM cvat_label_aliases WHERE dataset_id=%s", (dataset_id,))
        if aliases:
            with connection.cursor() as cursor:
                cursor.executemany("INSERT INTO cvat_label_aliases(dataset_id,source_name,target_name,updated_by) VALUES(%s,%s,%s,%s)",
                    [(dataset_id, source, target, actor) for source, target in sorted(aliases.items())])


def image_orientations(pool: ConnectionPool, dataset_id: UUID, content_hashes: list[bytes] | None = None) -> dict[str, int]:
    """content_sha256 hex -> orientation for the dataset's corrected images (all of them when no hashes are given)."""
    with pool.connection() as connection:
        if content_hashes is None:
            rows = connection.execute("SELECT encode(content_sha256,'hex'), orientation FROM image_orientations WHERE dataset_id=%s",
                (dataset_id,)).fetchall()
        else:
            rows = connection.execute("SELECT encode(content_sha256,'hex'), orientation FROM image_orientations "
                "WHERE dataset_id=%s AND content_sha256 = ANY(%s)", (dataset_id, content_hashes)).fetchall()
    return {str(digest): int(orientation) for digest, orientation in rows}


def set_image_orientation(pool: ConnectionPool, dataset_id: UUID, content_hash: bytes, orientation: int, actor: str) -> None:
    with pool.connection() as connection, connection.transaction():
        if orientation == 1:
            connection.execute("DELETE FROM image_orientations WHERE dataset_id=%s AND content_sha256=%s", (dataset_id, content_hash))
        else:
            connection.execute("INSERT INTO image_orientations(dataset_id,content_sha256,orientation,updated_by) VALUES(%s,%s,%s,%s) "
                "ON CONFLICT (dataset_id,content_sha256) DO UPDATE SET orientation=EXCLUDED.orientation, "
                "updated_by=EXCLUDED.updated_by, updated_at=now()", (dataset_id, content_hash, orientation, actor))
