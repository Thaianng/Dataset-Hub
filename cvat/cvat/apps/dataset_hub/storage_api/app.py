from storage_api.routers import documents, label_search, data_studio, training
from storage_api.routers import mlops
from storage_api.ivp import IvpAuthenticationError, IvpError
from storage_api.coder_client import CoderConnectionError
from storage_api.openai_infer import InferError
from storage_api.training_scripts import SYNC_TOKEN_PREFIX, resolve_sync_token, sync_token_allows
from storage_api.mcp_tokens import MCP_TOKEN_PREFIX, resolve as resolve_mcp_token
from storage_api.training_tokens import RUN_TOKEN_PREFIX, resolve_run_token, run_token_allows
import hmac
import logging
from threading import Event
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from storage_api.auth import CurrentUser, hash_api_key
from storage_api.database import DatabaseConnector
from storage_api.deps import StorageContext, context
from storage_api.errors import ActivityUnavailableError, ConflictError, MembersTooLargeError
from storage_api.cvat_client import CVATError
from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.large_file_worker import start_worker_thread as start_large_file_worker
from storage_api.pii_scan_worker import start_worker_thread as start_pii_scan_worker
from storage_api.prelabel_worker import start_worker_thread as start_prelabel_worker
from storage_api.infer_worker import start_worker_threads as start_infer_workers
from storage_api.routers import (
    admin,
    archive_reviews,
    asset_workspace,
    version_diff,
    workspace_updates,
    revert,
    cvat,
    cvat_status,
    workforce,
    workforce_performance,
    workforce_planning,
    workforce_capacity,
    workforce_transfer,
    annotations,
    client,
    assets,
    datasets,
    dataset_links,
    dataset_merge,
    dataset_samples,
    dataset_exports,
    ingest,
    pii_scan,
    prelabel,
    uploads,
    upload_sessions,
    versions,
)
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_settings()
    database = DatabaseConnector(
        settings.database_url,
        settings.database_pool_min_size,
        settings.database_pool_max_size,
    )
    database.open()
    from cvat.apps.dataset_hub.workforce_metadata import workforce_metadata_pool
    workforce_database = workforce_metadata_pool()
    workforce_database.wait(timeout=30)
    s3 = S3Connector(
        internal_endpoint=settings.s3_internal_endpoint,
        public_endpoint=settings.s3_public_endpoint,
        access_key_id=settings.s3_access_key_id,
        secret_access_key=settings.s3_secret_access_key,
        region=settings.s3_region,
        addressing_style=settings.s3_addressing_style,
        bucket=settings.s3_bucket,
        key_prefix=settings.s3_key_prefix,
        presigned_url_ttl_seconds=settings.presigned_url_ttl_seconds,
        max_pool_connections=settings.ingest_workers * 2,
    )
    # Catalog Iceberg đặt trên chính PostgreSQL đang có — không thêm service
    # nào để vận hành. Warehouse nằm dưới cùng prefix curated/ với manifest.
    iceberg = IcebergConnector(
        sql_catalog(
            database_url=settings.database_url,
            warehouse=f"s3://{settings.s3_bucket}/{s3.curated_root}iceberg",
            s3_endpoint=settings.s3_internal_endpoint,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key,
            region=settings.s3_region,
            addressing_style=settings.s3_addressing_style,
        )
    )
    app.state.storage = StorageContext(
        settings=settings, database=database, s3=s3, iceberg=iceberg
    )
    start_prelabel_worker(database, s3, settings, iceberg)
    start_infer_workers(database, s3, settings)
    start_pii_scan_worker(database, s3, settings)
    start_large_file_worker(database, s3, settings)
    from storage_api.cvat_sync_worker import start_sync_worker
    sync_stopped = Event()
    sync_worker = start_sync_worker(app.state.storage, sync_stopped)
    from storage_api.comparison_worker import start_comparison_worker
    comparison_worker = start_comparison_worker(app.state.storage, sync_stopped)
    from storage_api.archive_review_worker import start_review_worker
    archive_worker = start_review_worker(app.state.storage, sync_stopped)
    from storage_api.upload_batch_worker import start_upload_batch_worker
    upload_batch_worker = start_upload_batch_worker(app.state.storage, sync_stopped)
    from storage_api.workforce_worker import start_allocation_worker
    allocation_worker = start_allocation_worker(app.state.storage, sync_stopped)
    from storage_api.cvat_provision_worker import start_provision_worker
    provision_worker = start_provision_worker(app.state.storage, sync_stopped)
    from storage_api.publication_worker import start_publication_worker
    publication_worker = start_publication_worker(app.state.storage, sync_stopped)
    from storage_api.dataset_exports import start_export_worker
    export_worker = start_export_worker(app.state.storage, sync_stopped)
    from storage_api.daily_report_worker import start_daily_report_worker
    report_worker = start_daily_report_worker(app.state.storage, sync_stopped)
    from storage_api.job_alert_worker import start_job_alert_worker
    alert_worker = start_job_alert_worker(app.state.storage, sync_stopped)
    from storage_api.readiness_worker import start_readiness_worker
    readiness_worker = start_readiness_worker(app.state.storage, sync_stopped)
    try:
        yield
    finally:
        sync_stopped.set()
        sync_worker.join(timeout=65)
        comparison_worker.join(timeout=65)
        archive_worker.join(timeout=65)
        upload_batch_worker.join(timeout=65)
        allocation_worker.join(timeout=65)
        provision_worker.join(timeout=65)
        publication_worker.join(timeout=65)
        export_worker.join(timeout=65)
        report_worker.join(timeout=65)
        alert_worker.join(timeout=65)
        readiness_worker.join(timeout=65)
        workforce_database.close()
        workforce_metadata_pool.cache_clear()
        database.close()


app = FastAPI(
    title="Dataset Hub Storage API",
    version="0.4.0",
    summary="Landing -> CAS -> images, annotations and immutable dataset versions",
    lifespan=lifespan,
)

_cors_origins = [
    origin for origin in os.environ.get("CORS_ALLOW_ORIGINS", "").split(",") if origin
]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# Public infrastructure routes do not expose user data.
PUBLIC_PATH_PREFIXES = (
    "/health",
    "/docs",
)

# Internal callers represent a trusted process rather than a user, so these
# routes use the shared X-Service-Key credential. Chỉ NiFi đi qua đây: nó nhận
# việc từ sổ ingest_sources, không đại diện cho user nào.
SERVICE_PATH_PREFIXES = (
    "/v1/ingest/sources/claim",
    "/v1/ingest/sources/",
)

# HAI caller hợp lệ, hai cơ chế xác thực khác nhau — không gộp vào
# SERVICE_PATH_PREFIXES được vì service key so bằng hmac.compare_digest với 1
# secret cố định, còn API key phải tra DB, và quyền hạn cũng khác (service tin
# cậy tuyệt đối; user phải qua require_owner ở route).
#
# /v1/ingest/commit: NiFi (X-Service-Key) và UI upload trực tiếp
# (NewDatasetPage.tsx, X-API-Key của user thật). Route CŨ chỉ nhận
# X-Service-Key khiến UI luôn 401 — xác nhận bằng lỗi thật khi upload ảnh từ UI.
#
# /v1/{uploads,annotations}/presign: CLI nạp hàng loạt
# (storage_client/uploader.py, annotation_uploader.py, pdf_uploader.py) dùng
# X-API-Key của người chạy; smoke test dùng X-Service-Key. Hai route này TỪNG
# nằm trong SERVICE_PATH_PREFIXES, nên `make upload` với --api-key luôn 401 ở
# bước xin chỗ đổ byte trong khi bước /v1/ingest/commit ngay sau đó lại qua
# được — CLI hỏng giữa chừng chứ không phải hỏng rõ ràng. Cho service key đi
# tiếp (smoke, và NiFi nếu sau này cần) nhưng user key mới là đường chính, và
# nó bị require_owner chặn đúng bộ (routers/uploads.py::presign_batch).
DUAL_AUTH_PATH_PREFIXES = (
    "/v1/ingest/commit",
    "/v1/annotations/presign",
    "/v1/uploads/presign",
)


def path_matches_scope(path: str, prefixes: tuple[str, ...]) -> bool:
    """Match an exact path or a descendant without accepting lookalike prefixes."""
    return any(
        path == prefix.rstrip("/") or path.startswith(f"{prefix.rstrip('/')}/")
        for prefix in prefixes
    )


@app.middleware("http")
async def authenticate(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Xác thực (request này là ai) — KHÔNG phải uỷ quyền (được đụng gì).
    Uỷ quyền là quyết định riêng ở từng route/query, xem require_owner() trong
    deps.py và db/datasets.py::search_datasets(). Middleware chứ không
    Depends(): 45 route hiện có đều tự gọi context(request), không route nào
    dùng Depends() — thêm Depends() riêng cho auth nghĩa là sửa tay 45 chữ ký
    hàm."""
    path = request.url.path
    if path_matches_scope(path, PUBLIC_PATH_PREFIXES):
        return await call_next(request)
    storage = context(request)
    if path_matches_scope(path, SERVICE_PATH_PREFIXES):
        service_key = request.headers.get("X-Service-Key", "")
        if not hmac.compare_digest(service_key, storage.settings.internal_service_key):
            return JSONResponse(status_code=401, content={"detail": "invalid service credential"})
        request.state.current_user = None
        return await call_next(request)
    # X-Service-Key CHỈ khi caller thực sự gửi header đó — không ép buộc mọi
    # request tới đây phải có nó, vì UI (X-API-Key) cũng gọi được route này.
    # So sánh bằng hmac.compare_digest kể cả khi service_key rỗng (tránh
    # timing side-channel), nhưng KHÔNG 401 nếu sai — rơi tiếp xuống nhánh
    # X-API-Key thay vì chặn cứng như SERVICE_PATH_PREFIXES ở trên.
    if path_matches_scope(path, DUAL_AUTH_PATH_PREFIXES):
        service_key = request.headers.get("X-Service-Key", "")
        if service_key and hmac.compare_digest(service_key, storage.settings.internal_service_key):
            request.state.current_user = None
            return await call_next(request)
    raw_key = request.headers.get("X-API-Key")
    proxy_secret = request.headers.get("X-CVAT-Proxy-Secret")
    if proxy_secret is not None:
        expected_secret = os.environ.get("CVAT_PROXY_SECRET", "")
        cvat_user_id = request.headers.get("X-CVAT-User-ID", "")
        if not expected_secret or not hmac.compare_digest(proxy_secret, expected_secret) or not cvat_user_id.isdecimal():
            return JSONResponse(status_code=401, content={"detail": "invalid CVAT proxy credential"})
        request.state.cvat_user_id = int(cvat_user_id)
        if path != "/v1/me/cvat-link":
            cvat_user = storage.database.resolve_cvat_user(int(cvat_user_id))
            if cvat_user is None:
                return JSONResponse(status_code=403, content={"detail": "CVAT account is not linked to an active Dataset Hub account"})
            # These job routes check assignment and team review themselves (routers.cvat_status.job_scope).
            if storage.database.is_annotator(cvat_user.user_id) and not (
                (request.method == "POST" and re.fullmatch(r"/v1/cvat/jobs/[0-9]+/objects", path))
                or (request.method == "GET" and re.fullmatch(r"/v1/cvat/jobs/[0-9]+/handoff-shapes", path))
            ):
                return JSONResponse(status_code=403, content={"detail": "Annotator accounts can access assigned CVAT jobs only"})
            request.state.current_user = cvat_user
            return await call_next(request)
    if raw_key and raw_key.startswith(SYNC_TOKEN_PREFIX):
        sync = resolve_sync_token(storage.database._pool, raw_key)
        if sync is None:
            return JSONResponse(status_code=401, content={"detail": "data synchronization token is invalid, expired or revoked"})
        sync_user, sync_run = sync
        if not sync_token_allows(request.method, path, sync_run):
            return JSONResponse(status_code=403, content={"detail": "data synchronization token cannot access this path"})
        request.state.current_user = sync_user
        return await call_next(request)
    if raw_key and raw_key.startswith(RUN_TOKEN_PREFIX):
        run = resolve_run_token(storage.database._pool, raw_key)
        if run is None:
            return JSONResponse(status_code=401, content={"detail": "training run token is invalid, expired or revoked"})
        run_user, pairs = run
        if not run_token_allows(request.method, path, pairs):
            return JSONResponse(status_code=403, content={"detail": "training run token cannot access this path"})
        request.state.current_user = run_user
        return await call_next(request)
    if raw_key and raw_key.startswith(MCP_TOKEN_PREFIX):
        mcp_user = resolve_mcp_token(storage.database._pool, raw_key)
        if mcp_user is None:
            return JSONResponse(status_code=401, content={"detail": "MCP token is invalid, expired or revoked"})
        if path != "/v1/mcp":
            return JSONResponse(status_code=403, content={"detail": "MCP tokens open the /v1/mcp endpoint only"})
        request.state.current_user = mcp_user
        return await call_next(request)
    user_row = storage.database.resolve_api_key(hash_api_key(raw_key)) if raw_key else None
    if user_row is None:
        return JSONResponse(
            status_code=401, content={"detail": "missing or invalid X-API-Key header"}
        )
    if storage.database.is_annotator(user_row["user_id"]):
        return JSONResponse(status_code=403, content={"detail": "Annotator accounts cannot access Dataset Hub"})
    request.state.current_user = CurrentUser(**user_row)
    return await call_next(request)


from psycopg.errors import ObjectNotInPrerequisiteState


@app.exception_handler(ObjectNotInPrerequisiteState)
@app.exception_handler(ConflictError)
async def workspace_write_conflict(request: Request, error: ObjectNotInPrerequisiteState | ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(error)})


@app.exception_handler(CVATError)
async def cvat_service_error(request: Request, error: CVATError) -> JSONResponse:
    logger.warning("CVAT request failed", extra={"path": request.url.path, "error": str(error)})
    return JSONResponse(status_code=502, content={"detail": str(error)})


@app.exception_handler(CVATAnnotationError)
async def cvat_annotation_error(request: Request, error: CVATAnnotationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(error)})


@app.exception_handler(ActivityUnavailableError)
async def activity_unavailable(request: Request, error: ActivityUnavailableError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.exception_handler(MembersTooLargeError)
async def members_too_large_handler(
    request: Request, error: Exception
) -> JSONResponse:
    """413 chứ không 500: version quá lớn để nạp cả partition vào RAM là giới
    hạn ĐÃ BIẾT của thiết kế hiện tại (xem iceberg.py::MAX_MEMBERS_IN_MEMORY),
    không phải sự cố.

    Bắt ở cấp app vì lỗi này nổi lên từ nhiều đường khác nhau — freeze,
    /members, /compare, /annotation-rows — bắt từng endpoint sẽ là nhiều bản
    sao của cùng một khối.
    """
    logger.warning("members too large", extra={"path": request.url.path, "error": str(error)})
    return JSONResponse(
        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        content={"detail": str(error)},
    )


app.include_router(uploads.router)
app.include_router(upload_sessions.router)
app.include_router(ingest.router)
app.include_router(assets.router)
app.include_router(asset_workspace.router)
app.include_router(version_diff.router)
app.include_router(workspace_updates.router)
app.include_router(revert.router)
app.include_router(prelabel.router)
app.include_router(pii_scan.router)
app.include_router(annotations.router)
app.include_router(client.router)
app.include_router(admin.router)
app.include_router(documents.router)
app.include_router(label_search.router)
app.include_router(data_studio.router)
app.include_router(archive_reviews.router)
app.include_router(cvat.router)
from storage_api.routers import cvat_provision
app.include_router(cvat_provision.router)
app.include_router(cvat_status.router)
app.include_router(workforce.router)
app.include_router(workforce_performance.router)
app.include_router(workforce_planning.router)
app.include_router(workforce_capacity.router)
app.include_router(workforce_transfer.router)
app.include_router(workforce.admin_router)
app.include_router(datasets.router)
app.include_router(dataset_links.router)
app.include_router(dataset_merge.router)
app.include_router(dataset_exports.router)
app.include_router(dataset_samples.router)
app.include_router(versions.router)
from storage_api.routers import training_scripts
app.include_router(training.router)
app.include_router(training_scripts.router)
app.include_router(mlops.router)
from storage_api.routers import mcp as mcp_routes
app.include_router(mcp_routes.router)


@app.exception_handler(IvpError)
@app.exception_handler(CoderConnectionError)
@app.exception_handler(InferError)
async def mlops_service_error(request: Request, error: RuntimeError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(error)})


@app.exception_handler(IvpAuthenticationError)
async def ivp_authentication_error(request: Request, error: IvpAuthenticationError) -> JSONResponse:
    # This is an upstream credential failure, not a missing Hub login or a transient gateway failure.
    return JSONResponse(status_code=424, content={"detail": str(error)})
