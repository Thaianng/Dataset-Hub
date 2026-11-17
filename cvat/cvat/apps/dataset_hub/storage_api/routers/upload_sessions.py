"""Server-side progress and identity for resumable CLI uploads."""

from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response, status
from storage_api.native_database import NativeDatabaseRoute
from psycopg.types.json import Jsonb
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from storage_api.deps import context, current_user, require_owner
from storage_api.models import IngestBatchReport, IngestCommitRequest

router = APIRouter(route_class=NativeDatabaseRoute)


class UploadSessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    client_key: str = Field(min_length=16, max_length=128)
    source_system: str = Field(min_length=1, max_length=128)
    source_root: str = Field(min_length=1, max_length=4096)


class UploadProgress(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["scanning", "uploading", "completed", "failed"]
    discovered_files: int = Field(ge=0)
    total_bytes: int = Field(ge=0)
    uploaded_files: int = Field(ge=0)
    uploaded_bytes: int = Field(ge=0)
    committed_files: int = Field(ge=0)
    failed_files: int = Field(ge=0)
    error: str | None = Field(max_length=4096)


class UploadSessionResponse(UploadProgress):
    session_id: UUID
    dataset_id: UUID
    client_key: str
    source_system: str
    source_root: str
    created_at: datetime
    updated_at: datetime


class UploadBatchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    session_id: UUID
    batch_id: str
    status: Literal["queued", "running", "completed", "failed"]
    report: IngestBatchReport | None
    error: str | None
    created_at: datetime
    updated_at: datetime


MAX_PENDING_BATCHES = 8
UPLOAD_SESSION_COLUMNS = """session_id,dataset_id,client_key,source_system,source_root,status,
    discovered_files,total_bytes,uploaded_files,uploaded_bytes,committed_files,failed_files,
    error,created_at,updated_at"""
UPLOAD_BATCH_COLUMNS = "session_id,batch_id,status,report,error,created_at,updated_at"


def read_session(request: Request, dataset_id: UUID, session_id: UUID) -> UploadSessionResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    with storage.database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                f"SELECT {UPLOAD_SESSION_COLUMNS} FROM upload_sessions WHERE dataset_id=%s AND session_id=%s",
                (dataset_id, session_id),
            ).fetchone()
    if row is None:
        raise HTTPException(404, "Upload session does not belong to this dataset")
    return UploadSessionResponse.model_validate(row)


@router.post("/v1/datasets/{dataset_id}/upload-sessions", response_model=UploadSessionResponse)
def create_session(dataset_id: UUID, body: UploadSessionCreate, request: Request) -> UploadSessionResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    user = current_user(request)
    with storage.database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                f"""INSERT INTO upload_sessions(session_id,dataset_id,client_key,source_system,source_root,status,created_by)
                   VALUES(%s,%s,%s,%s,%s,'scanning',%s)
                   ON CONFLICT(dataset_id,client_key) DO UPDATE SET updated_at=now()
                   RETURNING {UPLOAD_SESSION_COLUMNS}""",
                (uuid4(), dataset_id, body.client_key, body.source_system, body.source_root,
                 None if user is None else user.user_id),
            ).fetchone()
    return UploadSessionResponse.model_validate(row)


@router.get("/v1/datasets/{dataset_id}/upload-sessions", response_model=list[UploadSessionResponse])
def list_sessions(dataset_id: UUID, request: Request) -> list[UploadSessionResponse]:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    with storage.database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                f"SELECT {UPLOAD_SESSION_COLUMNS} FROM upload_sessions WHERE dataset_id=%s ORDER BY updated_at DESC LIMIT 50",
                (dataset_id,),
            ).fetchall()
    return [UploadSessionResponse.model_validate(row) for row in rows]


@router.get("/v1/datasets/{dataset_id}/upload-sessions/{session_id}", response_model=UploadSessionResponse)
def get_session(dataset_id: UUID, session_id: UUID, request: Request) -> UploadSessionResponse:
    return read_session(request, dataset_id, session_id)


@router.post("/v1/datasets/{dataset_id}/upload-sessions/{session_id}/progress", response_model=UploadSessionResponse)
def update_progress(dataset_id: UUID, session_id: UUID, body: UploadProgress, request: Request) -> UploadSessionResponse:
    read_session(request, dataset_id, session_id)
    if body.committed_files + body.failed_files > body.discovered_files:
        raise HTTPException(422, "Committed and failed files exceed discovered files")
    if body.uploaded_files > body.discovered_files or body.uploaded_bytes > body.total_bytes:
        raise HTTPException(422, "Uploaded progress exceeds discovered inventory")
    if body.status == "completed" and (body.committed_files != body.discovered_files or body.failed_files != 0):
        raise HTTPException(422, "A completed session must commit every discovered file without failures")
    storage = context(request)
    with storage.database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                f"""UPDATE upload_sessions SET status=%s,discovered_files=%s,total_bytes=%s,
                   uploaded_files=%s,uploaded_bytes=%s,committed_files=%s,failed_files=%s,
                   error=%s,updated_at=now() WHERE dataset_id=%s AND session_id=%s RETURNING {UPLOAD_SESSION_COLUMNS}""",
                (body.status, body.discovered_files, body.total_bytes, body.uploaded_files,
                 body.uploaded_bytes, body.committed_files, body.failed_files, body.error,
                 dataset_id, session_id),
            ).fetchone()
    return UploadSessionResponse.model_validate(row)


@router.post(
    "/v1/datasets/{dataset_id}/upload-sessions/{session_id}/batches",
    response_model=UploadBatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def enqueue_batch(
    dataset_id: UUID,
    session_id: UUID,
    body: IngestCommitRequest,
    request: Request,
    response: Response,
) -> UploadBatchResponse:
    read_session(request, dataset_id, session_id)
    if body.dataset_id != dataset_id:
        raise HTTPException(422, "Batch dataset_id does not match the upload session")
    storage = context(request)
    payload = body.model_dump(mode="json")
    with storage.database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext('dataset-hub:upload-queue-capacity'))"
            )
            existing = cursor.execute(
                f"SELECT request_body,{UPLOAD_BATCH_COLUMNS} FROM upload_session_batches WHERE session_id=%s AND batch_id=%s",
                (session_id, body.batch_id),
            ).fetchone()
            if existing is not None:
                existing_payload = existing.pop("request_body")
                if existing_payload != payload:
                    raise HTTPException(409, "Batch ID is already queued with different items")
                if existing["status"] == "failed":
                    row = cursor.execute(
                        f"""UPDATE upload_session_batches SET status='queued',report=NULL,error=NULL,updated_at=now()
                           WHERE session_id=%s AND batch_id=%s RETURNING {UPLOAD_BATCH_COLUMNS}""",
                        (session_id, body.batch_id),
                    ).fetchone()
                    return UploadBatchResponse.model_validate(row)
                response.status_code = status.HTTP_200_OK
                return UploadBatchResponse.model_validate(existing)
            pending = cursor.execute(
                "SELECT count(*) AS pending_count FROM upload_session_batches WHERE status IN ('queued','running')"
            ).fetchone()
            if pending is None or int(pending["pending_count"]) >= MAX_PENDING_BATCHES:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    "Upload processing queue is full; retry this batch after 2 seconds",
                    headers={"Retry-After": "2"},
                )
            row = cursor.execute(
                f"""INSERT INTO upload_session_batches(session_id,batch_id,request_body)
                   VALUES(%s,%s,%s) RETURNING {UPLOAD_BATCH_COLUMNS}""",
                (session_id, body.batch_id, Jsonb(payload)),
            ).fetchone()
    return UploadBatchResponse.model_validate(row)


@router.get(
    "/v1/datasets/{dataset_id}/upload-sessions/{session_id}/batches/{batch_id}",
    response_model=UploadBatchResponse,
)
def get_batch(
    dataset_id: UUID, session_id: UUID, batch_id: str, request: Request
) -> UploadBatchResponse:
    read_session(request, dataset_id, session_id)
    storage = context(request)
    with storage.database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                f"SELECT {UPLOAD_BATCH_COLUMNS} FROM upload_session_batches WHERE session_id=%s AND batch_id=%s",
                (session_id, batch_id),
            ).fetchone()
    if row is None:
        raise HTTPException(404, "Upload batch does not belong to this session")
    return UploadBatchResponse.model_validate(row)
