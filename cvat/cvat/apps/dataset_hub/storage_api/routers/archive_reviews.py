"""Browse staged archive folders and explicitly select data and label files."""

from uuid import UUID
from pathlib import PurePosixPath
import mimetypes
from fastapi import APIRouter, HTTPException, Request, Query
from storage_api.native_database import NativeDatabaseRoute
from psycopg.rows import dict_row
from pydantic import BaseModel
from storage_api.deps import context, require_owner, actor_name
from storage_api.archive_review_models import ArchiveReview, ReviewSelection, ReviewImport, ReviewLanding
from storage_api.archive_review_store import queue_review, review_entries
from storage_api.archive_review_format import detect_label_format
from storage_api.archive_review_extract import member_path

router = APIRouter(route_class=NativeDatabaseRoute)


class FolderEntry(BaseModel):
    path: str
    directory: bool
    files: int
    size_bytes: int
    role: str


class FolderPage(BaseModel):
    items: list[FolderEntry]
    next_offset: int | None
    data_count: int
    label_count: int
    ignored_count: int
    total_count: int


def authorize(request: Request, dataset_id: UUID, review_id: UUID) -> ArchiveReview:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    with storage.database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute('SELECT * FROM ingest_archive_reviews WHERE review_id=%s AND dataset_id=%s', (review_id,dataset_id)).fetchone()
    if row is None:
        raise HTTPException(404, 'Archive review does not belong to this dataset')
    return ArchiveReview.model_validate(row)


def prefix_pattern(directory: str) -> str:
    return directory.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def directory_prefix(directory: str) -> str:
    if not directory:
        return ''
    try:
        return member_path(directory).rstrip('/') + '/'
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post('/v1/ingest/sources/{source_id}/items/{item_index}/stage-archive')
def stage_archive(source_id: UUID, item_index: int, body: ReviewLanding, request: Request) -> dict[str, UUID]:
    storage = context(request)
    if not body.landing_key.startswith(storage.s3.raw_root + 'landing/'):
        raise HTTPException(422, 'Archive must belong to landing storage')
    with storage.database.comparison_connection() as connection:
        row = connection.execute('SELECT 1 FROM ingest_source_items WHERE source_id=%s AND item_index=%s', (source_id,item_index)).fetchone()
    if row is None:
        raise HTTPException(404, 'Unknown source item')
    storage.s3.object_size(storage.s3.bucket, body.landing_key)
    identifier = queue_review(storage.database, source_id, item_index, body.landing_key, body.filename)
    storage.database.mark_source_item_landed(source_id, item_index)
    return {'review_id': identifier}


@router.get('/v1/datasets/{dataset_id}/archive-reviews', response_model=list[ArchiveReview])
def list_reviews(dataset_id: UUID, request: Request) -> list[ArchiveReview]:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    with storage.database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return [ArchiveReview.model_validate(row) for row in cursor.execute(
                'SELECT * FROM ingest_archive_reviews WHERE dataset_id=%s ORDER BY created_at DESC', (dataset_id,)).fetchall()]


@router.get('/v1/datasets/{dataset_id}/archive-reviews/{review_id}/entries', response_model=FolderPage)
def entries(dataset_id: UUID, review_id: UUID, request: Request, directory: str = '', offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200)) -> FolderPage:
    authorize(request, dataset_id, review_id)
    prefix = directory_prefix(directory)
    with context(request).database.comparison_connection() as connection:
        rows = connection.execute('''WITH subtree AS (
            SELECT substring(path from %s) AS relative,role,size_bytes FROM ingest_archive_entries
            WHERE review_id=%s AND path LIKE %s
        ) SELECT split_part(relative,'/',1),bool_or(strpos(relative,'/')>0),count(*),sum(size_bytes),
            CASE WHEN count(DISTINCT role)=1 THEN min(role) ELSE 'mixed' END
            FROM subtree GROUP BY split_part(relative,'/',1) ORDER BY bool_or(strpos(relative,'/')>0) DESC,1
            OFFSET %s LIMIT %s''', (len(prefix)+1,review_id,prefix_pattern(prefix),offset,limit+1)).fetchall()
        totals = connection.execute("SELECT count(*) FILTER(WHERE role='data'),count(*) FILTER(WHERE role='label'),count(*) FILTER(WHERE role='ignore'),count(*) FROM ingest_archive_entries WHERE review_id=%s", (review_id,)).fetchone()
    return FolderPage(items=[FolderEntry(path=prefix+row[0],directory=row[1],files=row[2],size_bytes=row[3],role=row[4]) for row in rows[:limit]],
        next_offset=offset+limit if len(rows)>limit else None,data_count=totals[0],label_count=totals[1],ignored_count=totals[2],total_count=totals[3])


@router.patch('/v1/datasets/{dataset_id}/archive-reviews/{review_id}/selection')
def select_entries(dataset_id: UUID, review_id: UUID, body: ReviewSelection, request: Request) -> dict[str, int]:
    authorize(request, dataset_id, review_id)
    if bool(body.paths) == (body.directory is not None):
        raise HTTPException(422, 'Select file paths or one folder, not both')
    with context(request).database.comparison_connection() as connection:
        state = connection.execute('SELECT status FROM ingest_archive_reviews WHERE review_id=%s FOR UPDATE', (review_id,)).fetchone()
        if state[0] != 'review':
            raise HTTPException(409, 'Selection is editable only after extraction and before importing')
        if body.directory is not None:
            prefix = directory_prefix(body.directory)
            changed = connection.execute('UPDATE ingest_archive_entries SET role=%s WHERE review_id=%s AND path LIKE %s', (body.role,review_id,prefix_pattern(prefix))).rowcount
        else:
            changed = connection.execute('UPDATE ingest_archive_entries SET role=%s WHERE review_id=%s AND path=ANY(%s)', (body.role,review_id,body.paths)).rowcount
        if changed == 0:
            raise HTTPException(404, 'No files match the selection')
    return {'changed': changed}


@router.get('/v1/datasets/{dataset_id}/archive-reviews/{review_id}/preview')
def preview(dataset_id: UUID, review_id: UUID, path: str, request: Request) -> dict[str, str | bool]:
    authorize(request, dataset_id, review_id)
    storage = context(request)
    with storage.database.comparison_connection() as connection:
        row = connection.execute('SELECT landing_key,size_bytes FROM ingest_archive_entries WHERE review_id=%s AND path=%s', (review_id,path)).fetchone()
    if row is None:
        raise HTTPException(404, 'File not found in archive review')
    mime = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    if mime in {'image/png','image/jpeg','image/webp','image/gif','image/bmp'}:
        return {'kind':'image', 'url':storage.s3.presign_preview_get(storage.s3.bucket,row[0])}
    if PurePosixPath(path).suffix.lower() in {'.json','.jsonl','.txt','.csv','.xml','.html','.md','.yaml','.yml'}:
        content = storage.s3.read_range(storage.s3.bucket,row[0],0,min(row[1],65536)) if row[1] else b''
        return {'kind':'text','text':content.decode('utf-8',errors='replace'),'truncated':row[1]>65536}
    return {'kind':'unsupported','text':f'No inline preview for {mime}'}


@router.post('/v1/datasets/{dataset_id}/archive-reviews/{review_id}/import')
def start_import(dataset_id: UUID, review_id: UUID, body: ReviewImport, request: Request) -> dict[str, str]:
    authorize(request, dataset_id, review_id)
    label_format = body.label_format
    if label_format == 'auto':
        storage = context(request)
        labels = review_entries(storage.database, review_id, 'label')
        try:
            label_format = detect_label_format(
                (entry.path, storage.s3.read_annotation_landing(entry.landing_key, storage.settings.max_annotation_bytes)
                 if PurePosixPath(entry.path).suffix.lower() == '.json' else b'')
                for entry in labels
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
    with context(request).database.comparison_connection() as connection:
        row = connection.execute("UPDATE ingest_archive_reviews SET status='importing',phase='import',error=NULL,task=%s,label_format=%s,created_by=%s WHERE review_id=%s AND status='review' RETURNING review_id", (body.task,label_format,actor_name(request),review_id)).fetchone()
        if row is None:
            raise HTTPException(409, 'Archive is not awaiting selection')
    return {'status':'importing'}


@router.post('/v1/datasets/{dataset_id}/archive-reviews/{review_id}/retry')
def retry_review(dataset_id: UUID, review_id: UUID, request: Request) -> dict[str, str]:
    authorize(request, dataset_id, review_id)
    with context(request).database.comparison_connection() as connection:
        row = connection.execute("UPDATE ingest_archive_reviews SET status=CASE WHEN phase='extract' THEN 'queued' WHEN EXISTS (SELECT 1 FROM image_aliases a WHERE a.dataset_id=ingest_archive_reviews.dataset_id AND a.attrs->>'archive_review_id'=ingest_archive_reviews.review_id::text) THEN 'importing' ELSE 'review' END,error=NULL WHERE review_id=%s AND status='failed' RETURNING status", (review_id,)).fetchone()
        if row is None:
            raise HTTPException(409, 'Only failed operations can be retried')
    return {'status':row[0]}


@router.get('/v1/ingest/sources/{source_id}/exists')
def source_dataset_exists(source_id: UUID, request: Request) -> dict[str, str]:
    with context(request).database.comparison_connection() as connection:
        row = connection.execute('SELECT s.dataset_id FROM ingest_sources s JOIN datasets d USING(dataset_id) WHERE s.source_id=%s AND d.deleted_at IS NULL', (source_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Source dataset no longer exists')
    return {'dataset_id':str(row[0])}
