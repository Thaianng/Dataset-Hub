"""Authorize archive preparation and browser downloads with the current user session."""

from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from fastapi import APIRouter, HTTPException, Request, Response
from storage_api.native_database import NativeDatabaseRoute
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from storage_api.dataset_exports import ExportStatus, get_export
from storage_api.dataset_download import download_chunks, download_headers
from storage_api.deps import context, current_user, require_owner

router = APIRouter(route_class=NativeDatabaseRoute)


class ExportRequest(BaseModel):
    dataset_version: str | None = Field(min_length=1,max_length=128)
    # Limit the archive to the images and labels of these CVAT jobs (live workspace only).
    cvat_job_ids: list[int] | None = Field(default=None,min_length=1,max_length=5000)


def client_address(request: Request) -> str | None:
    """First forwarded address (Traefik sets it), else the socket peer."""
    forwarded = request.headers.get("x-forwarded-for","").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else None)


def export_actor(request: Request) -> UUID:
    user = current_user(request)
    if user is None or user.dataset_scope is not None:
        raise HTTPException(403,"Tải ZIP cần tài khoản Dataset Hub; token của lượt training không được dùng cho chức năng này.")
    return user.user_id


@router.post("/v1/datasets/{dataset_id}/exports",response_model=ExportStatus,status_code=202)
def create_export(dataset_id: UUID, body: ExportRequest, request: Request) -> ExportStatus:
    storage = context(request)
    actor = export_actor(request)
    dataset = require_owner(storage,request,dataset_id,min_role="viewer")
    if dataset["deleted_at"] is not None:
        raise HTTPException(409,"Khôi phục dataset khỏi Thùng rác trước khi tải ZIP.")
    if body.dataset_version is not None and storage.database.version_by_dataset(dataset_id,body.dataset_version) is None:
        raise HTTPException(404,f"Version không tồn tại: dataset={dataset_id}, version={body.dataset_version}")
    jobs = None if body.cvat_job_ids is None else sorted(set(body.cvat_job_ids))
    if jobs is not None and body.dataset_version is not None:
        raise HTTPException(422,"Tải theo job chỉ dùng dữ liệu đang làm việc, không chọn version.")
    if jobs is not None and any(job <= 0 for job in jobs):
        raise HTTPException(422,"Mã job không hợp lệ.")
    identifier = uuid4()
    with storage.database.comparison_connection() as connection, connection.transaction():
        connection.execute("SELECT pg_advisory_xact_lock(%s)",(dataset_id.int % (2**63),))
        existing = connection.execute("SELECT export_id FROM dataset_exports WHERE dataset_id=%s AND requested_by=%s "
            "AND dataset_version IS NOT DISTINCT FROM %s AND cvat_job_ids IS NOT DISTINCT FROM %s::bigint[] "
            "AND state IN ('queued','building') AND expires_at>clock_timestamp()",
            (dataset_id,actor,body.dataset_version,jobs)).fetchone()
        if existing is not None:
            identifier = existing[0]
        else:
            scope = body.dataset_version or "live"
            if jobs is not None:
                scope = f"job-{jobs[0]}" if len(jobs) == 1 else f"{len(jobs)}-jobs"
            filename = f"{dataset['slug'].replace('/','-')}-{scope}.zip"
            user = current_user(request)
            connection.execute("INSERT INTO dataset_exports(export_id,dataset_id,requested_by,created_by,dataset_version,filename,s3_key,cvat_job_ids) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",(identifier,dataset_id,actor,user.display_name,body.dataset_version,filename,
                f"{storage.s3.curated_root}exports/{identifier}.zip",jobs))
        connection.execute("INSERT INTO audit_log(actor_id,action,dataset_id,detail) VALUES (%s,'dataset.export_requested',%s,%s)",
            (actor,dataset_id,Jsonb({"export_id":str(identifier),"dataset_version":body.dataset_version,"cvat_jobs":len(jobs or []),
                "reused":existing is not None,"ip":client_address(request)})))
    return get_export(storage,dataset_id,identifier,actor)


@router.get("/v1/datasets/{dataset_id}/exports/{export_id}",response_model=ExportStatus)
def export_status(dataset_id: UUID, export_id: UUID, request: Request) -> ExportStatus:
    storage = context(request)
    require_owner(storage,request,dataset_id,min_role="viewer")
    return get_export(storage,dataset_id,export_id,export_actor(request))


@router.delete("/v1/datasets/{dataset_id}/exports/{export_id}",status_code=204)
def cancel_export(dataset_id: UUID, export_id: UUID, request: Request) -> Response:
    storage = context(request)
    require_owner(storage,request,dataset_id,min_role="viewer")
    get_export(storage,dataset_id,export_id,export_actor(request))
    with storage.database.comparison_connection() as connection:
        connection.execute("UPDATE dataset_exports SET state='cancelled' WHERE export_id=%s",(export_id,))
    return Response(status_code=204)


@router.get("/v1/datasets/{dataset_id}/exports/{export_id}/download")
def download_export(dataset_id: UUID, export_id: UUID, request: Request) -> StreamingResponse:
    storage = context(request)
    require_owner(storage,request,dataset_id,min_role="viewer")
    actor = export_actor(request)
    result = get_export(storage,dataset_id,export_id,actor)
    headers = download_headers(storage,result)
    storage.database.record_audit(actor,"dataset.export_downloaded",dataset_id,{"export_id":str(export_id),
        "dataset_version":result.dataset_version,"filename":result.filename,"size_bytes":result.size_bytes,
        "n_images":result.n_images,"ip":client_address(request),"via":"api"})
    return StreamingResponse(download_chunks(storage,result),media_type="application/zip",headers=headers)
