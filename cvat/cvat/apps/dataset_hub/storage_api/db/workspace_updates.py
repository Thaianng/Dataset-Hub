"""Store image identities and resumable workspace update plans."""

from uuid import UUID
from psycopg.rows import dict_row
from psycopg.types.json import Json, Jsonb
from psycopg_pool import ConnectionPool
from pydantic import JsonValue

from storage_api.errors import ConflictError


def image_identities(pool: ConnectionPool, dataset_id: UUID) -> dict[str, str]:
    with pool.connection() as connection:
        rows = connection.execute("SELECT alias_id, asset_id FROM image_aliases WHERE dataset_id=%s", (dataset_id,)).fetchall()
    return {str(alias): str(asset) for alias, asset in rows}


def store_update(pool: ConnectionPool, update_id: UUID, dataset_id: UUID, payload: dict[str, JsonValue], generation: int, revision: int) -> None:
    with pool.connection() as connection:
        row = connection.execute("SELECT working_generation, working_revert_version, working_content_revision FROM datasets WHERE dataset_id=%s FOR UPDATE", (dataset_id,)).fetchone()
        if row != (generation, None, revision):
            raise ConflictError("Working data changed or an operation is pending; refresh before updating")
        connection.execute("INSERT INTO workspace_updates(update_id,dataset_id,payload) VALUES (%s,%s,%s)",
            (update_id, dataset_id, Json(payload)))
        connection.execute("UPDATE datasets SET working_revert_version=%s WHERE dataset_id=%s", (f"@update/{update_id}", dataset_id))


def read_update(pool: ConnectionPool, update_id: UUID, dataset_id: UUID) -> dict[str, JsonValue] | None:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT payload, completed FROM workspace_updates WHERE update_id=%s AND dataset_id=%s",
            (update_id, dataset_id)).fetchone()
    return row


def finish_update(pool: ConnectionPool, update_id: UUID, dataset_id: UUID, actor: UUID) -> None:
    with pool.connection() as connection:
        row = connection.execute("UPDATE workspace_updates SET completed=TRUE WHERE update_id=%s AND dataset_id=%s AND NOT completed RETURNING update_id",
            (update_id, dataset_id)).fetchone()
        if row is None:
            raise ConflictError(f"Workspace update already completed: update_id={update_id}")
        connection.execute("UPDATE datasets SET working_revert_version=NULL, working_generation=working_generation+1 WHERE dataset_id=%s", (dataset_id,))
        connection.execute("INSERT INTO audit_log(actor_id,action,dataset_id,detail) VALUES (%s,'dataset.updated',%s,%s)",
            (actor, dataset_id, Jsonb({"update_id": str(update_id)})))
