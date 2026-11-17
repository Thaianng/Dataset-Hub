"""Dataset provenance links, independent of image membership and frozen versions."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from storage_api.deps import context, current_user, require_owner

router = APIRouter(route_class=NativeDatabaseRoute)


class LinkedDataset(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    dataset_id: UUID
    slug: str
    pretty_name: str
    owner: str
    is_synthetic: bool


class DatasetLinks(BaseModel):
    sources: list[LinkedDataset]
    derived: list[LinkedDataset]
    can_edit: bool


class LinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_dataset_id: UUID


@router.get("/v1/datasets/{dataset_id}/links", response_model=DatasetLinks)
def get_links(dataset_id: UUID, request: Request) -> DatasetLinks:
    storage = context(request)
    dataset = require_owner(storage, request, dataset_id, min_role="viewer")
    user = current_user(request)
    requester = user.user_id if user is not None and not user.is_admin else None
    scope = list(user.dataset_scope) if user is not None and user.dataset_scope is not None else None
    can_edit = scope is None and (user is None or user.is_admin or dataset["owner_id"] == user.user_id
        or storage.database.dataset_member_role(dataset_id, user.user_id) == "editor")
    with storage.database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""
            SELECT d.dataset_id, d.slug, d.pretty_name, u.display_name AS owner, d.is_synthetic,
                l.dataset_id = %s AS is_source
            FROM dataset_links l JOIN datasets d ON d.dataset_id = CASE
                WHEN l.dataset_id = %s THEN l.source_dataset_id ELSE l.dataset_id END
            JOIN users u ON u.user_id=d.owner_id
            WHERE (l.dataset_id = %s OR l.source_dataset_id = %s) AND d.deleted_at IS NULL
                AND (%s::uuid[] IS NULL OR d.dataset_id = ANY(%s::uuid[]))
                AND (%s::uuid IS NULL OR d.owner_id = %s OR EXISTS (
                    SELECT 1 FROM dataset_members m WHERE m.dataset_id = d.dataset_id AND m.user_id = %s))
            ORDER BY d.pretty_name, d.dataset_id
        """, (dataset_id, dataset_id, dataset_id, dataset_id, scope, scope, requester, requester, requester)).fetchall()
    return DatasetLinks(sources=[LinkedDataset.model_validate(row) for row in rows if row["is_source"]],
        derived=[LinkedDataset.model_validate(row) for row in rows if not row["is_source"]], can_edit=can_edit)


@router.post("/v1/datasets/{dataset_id}/links", response_model=DatasetLinks, status_code=201)
def add_link(dataset_id: UUID, body: LinkRequest, request: Request) -> DatasetLinks:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="editor")
    require_owner(storage, request, body.source_dataset_id, min_role="viewer")
    if dataset_id == body.source_dataset_id:
        raise HTTPException(422, "Dataset không thể là nguồn của chính nó.")
    user = current_user(request)
    with storage.database.comparison_connection() as connection:
        # ponytail: serialize graph edits globally; use finer locks only if link traffic warrants it.
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended('dataset-source-links', 0))")
        active = connection.execute("SELECT dataset_id FROM datasets WHERE dataset_id = ANY(%s) "
            "AND deleted_at IS NULL ORDER BY dataset_id FOR SHARE", ([dataset_id, body.source_dataset_id],)).fetchall()
        if len(active) != 2:
            raise HTTPException(404, "Dataset hoặc dataset nguồn đã bị xóa. Tải lại danh sách trước khi liên kết.")
        duplicate = connection.execute("SELECT 1 FROM dataset_links WHERE dataset_id=%s AND source_dataset_id=%s",
            (dataset_id, body.source_dataset_id)).fetchone()
        if duplicate:
            raise HTTPException(409, "Dataset nguồn này đã được liên kết.")
        cycle = connection.execute("""WITH RECURSIVE ancestors(id) AS (
                SELECT %s::uuid UNION
                SELECT l.source_dataset_id FROM dataset_links l JOIN ancestors a ON l.dataset_id=a.id
            ) SELECT 1 FROM ancestors WHERE id=%s""", (body.source_dataset_id, dataset_id)).fetchone()
        if cycle:
            raise HTTPException(409, "Liên kết tạo vòng lặp nguồn dữ liệu. Hãy chọn một dataset gốc khác.")
        connection.execute("INSERT INTO dataset_links(dataset_id, source_dataset_id) VALUES (%s,%s)",
            (dataset_id, body.source_dataset_id))
        connection.execute("INSERT INTO audit_log(actor_id,action,dataset_id,detail) VALUES (%s,%s,%s,%s)",
            (user.user_id if user else None, "dataset.source_linked", dataset_id,
             Jsonb({"source_dataset_id": str(body.source_dataset_id)})))
    return get_links(dataset_id, request)


@router.delete("/v1/datasets/{dataset_id}/links/{source_dataset_id}", response_model=DatasetLinks)
def remove_link(dataset_id: UUID, source_dataset_id: UUID, request: Request) -> DatasetLinks:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="editor")
    user = current_user(request)
    with storage.database.comparison_connection() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended('dataset-source-links', 0))")
        removed = connection.execute("DELETE FROM dataset_links WHERE dataset_id=%s AND source_dataset_id=%s RETURNING dataset_id",
            (dataset_id, source_dataset_id)).fetchone()
        if removed is None:
            raise HTTPException(404, "Liên kết không còn tồn tại. Tải lại danh sách liên kết.")
        connection.execute("INSERT INTO audit_log(actor_id,action,dataset_id,detail) VALUES (%s,%s,%s,%s)",
            (user.user_id if user else None, "dataset.source_unlinked", dataset_id,
             Jsonb({"source_dataset_id": str(source_dataset_id)})))
    return get_links(dataset_id, request)
