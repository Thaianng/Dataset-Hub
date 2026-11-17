"""Paginated Custom documents and ordered pages from active dataset aliases."""

from uuid import UUID

from fastapi import APIRouter, Query, Request
from storage_api.native_database import NativeDatabaseRoute
from psycopg.rows import dict_row
from pydantic import BaseModel

from storage_api.deps import context, require_owner
from storage_api.models import AliasItem

router = APIRouter(route_class=NativeDatabaseRoute)
ACTIVE = """a.dataset_id=%s AND a.superseded_by IS NULL AND a.discarded_at IS NULL
    AND b.status='active' AND a.attrs->'custom_source'->>'document_id' IS NOT NULL"""
DOCUMENT = "a.attrs->'custom_source'->>'document_id'"


class DocumentItem(BaseModel):
    document_id: str
    sample_path: str
    page_count: int


class DocumentList(BaseModel):
    items: list[DocumentItem]
    next_cursor: str | None


class DocumentPages(BaseModel):
    items: list[AliasItem]
    next_offset: int | None


@router.get('/v1/datasets/{dataset_id}/documents', response_model=DocumentList)
def list_documents(
    dataset_id: UUID, request: Request, query: str = '', cursor: str = '',
    limit: int = Query(30, ge=1, le=100),
) -> DocumentList:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role='viewer')
    with storage.database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as reader:
        rows = reader.execute(f"""
            SELECT {DOCUMENT} AS document_id,
                   min(a.attrs->'custom_source'->>'sample_path') AS sample_path,
                   count(*) AS page_count
            FROM image_aliases a JOIN blobs b USING(content_sha256)
            WHERE {ACTIVE} AND {DOCUMENT}>%s AND strpos(lower({DOCUMENT}),lower(%s))>0
            GROUP BY {DOCUMENT} ORDER BY {DOCUMENT} LIMIT %s
        """, (dataset_id, cursor, query, limit + 1)).fetchall()
    items = [DocumentItem.model_validate(row) for row in rows[:limit]]
    return DocumentList(items=items, next_cursor=items[-1].document_id if len(rows)>limit else None)


@router.get('/v1/datasets/{dataset_id}/document-pages', response_model=DocumentPages)
def document_pages(
    dataset_id: UUID, document_id: str, request: Request,
    offset: int = Query(0, ge=0), limit: int = Query(24, ge=1, le=100),
) -> DocumentPages:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role='viewer')
    with storage.database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as reader:
        rows = reader.execute(f"""
            SELECT a.alias_id,a.dataset_id,encode(a.content_sha256,'hex') AS content_sha256,
                a.source_system,a.original_name,a.original_path,a.attrs,a.ingested_at,
                b.s3_bucket,b.s3_key,b.mime,b.size_bytes,i.width,i.height,i.phash64
            FROM image_aliases a JOIN blobs b USING(content_sha256) JOIN display_images i USING(content_sha256)
            WHERE {ACTIVE} AND {DOCUMENT}=%s
            ORDER BY (a.attrs->'custom_source'->>'page_index')::bigint,a.original_name,a.alias_id
            OFFSET %s LIMIT %s
        """, (dataset_id, document_id, offset, limit + 1)).fetchall()
    return DocumentPages(items=[AliasItem(**row, url=storage.s3.presign_preview_get(row['s3_bucket'],row['s3_key']))
        for row in rows[:limit]], next_offset=offset+limit if len(rows)>limit else None)
