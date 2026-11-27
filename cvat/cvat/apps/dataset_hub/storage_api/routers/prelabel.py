from uuid import UUID, uuid4
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status
from storage_api.native_database import NativeDatabaseRoute

from storage_api.db import prelabel as prelabel_db
from storage_api.prelabel_endpoint import (
    EndpointPrelabelStart, PrelabelEndpointConfig, PrelabelEndpointDefaults, PrelabelPreviewRequest, PrelabelPreviewResponse,
    PrelabelPreviewRow, checked_preview_result, configured_prelabel_endpoint, get_preview,
    save_preview,
)
from storage_api.openai_infer import HTML_LAYOUT_PROMPT, InferError
from storage_api.deps import (
    require_image_dataset,
    StorageContext,
    context,
    current_user,
    require_owner,
    stamp_creator,
)
from storage_api.models import (
    PrelabelReleaseRequest,
    PrelabelRunResponse,
    PrelabelFailuresResponse,
    PrelabelResultsResponse,
    Sha256Hex,
    SearchRequest,
    VersionResponse,
)
from storage_api.errors import ConflictError
from storage_api.prelabel_version import release_prelabel_version
from storage_api.ivp import InferResult

router = APIRouter(route_class=NativeDatabaseRoute)


@router.get("/v1/datasets/{dataset_id}/prelabel/defaults", response_model=PrelabelEndpointDefaults)
def endpoint_prelabel_defaults(dataset_id: UUID, request: Request) -> PrelabelEndpointDefaults:
    require_owner(context(request), request, dataset_id)
    return PrelabelEndpointDefaults(prompt=HTML_LAYOUT_PROMPT, max_tokens=8192)


@router.post("/v1/datasets/{dataset_id}/prelabel/preview", response_model=PrelabelPreviewResponse)
def preview_endpoint_prelabel(dataset_id: UUID, body: PrelabelPreviewRequest, request: Request) -> PrelabelPreviewResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Custom endpoint prelabel requires a Hub admin, as in Infer")
    if not storage.database.active_dataset_image_hashes(dataset_id, [bytes.fromhex(body.content_sha256)]):
        raise HTTPException(404, f"Preview image is not active in dataset: dataset_id={dataset_id}, content_sha256={body.content_sha256}")
    config = PrelabelEndpointConfig.model_validate(body.model_dump(exclude={"content_sha256"}))
    row = PrelabelPreviewRow(preview_id=uuid4(), dataset_id=dataset_id, actor_id=user.user_id,
        content_sha256=body.content_sha256, config=config, result=None, status="pending", error_msg=None,
        created_at=datetime.now(UTC))
    save_preview(storage.database._pool, row)
    return PrelabelPreviewResponse.model_validate(row.model_dump())


@router.get("/v1/datasets/{dataset_id}/prelabel/preview/{preview_id}", response_model=PrelabelPreviewResponse)
def endpoint_prelabel_preview_status(dataset_id: UUID, preview_id: UUID, request: Request) -> PrelabelPreviewResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Custom endpoint prelabel requires a Hub admin, as in Infer")
    try:
        row = get_preview(storage.database._pool, preview_id, dataset_id, user.user_id)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    return PrelabelPreviewResponse.model_validate(row.model_dump())


@router.post("/v1/datasets/{dataset_id}/prelabel/endpoint/run", response_model=PrelabelRunResponse, status_code=201)
def start_endpoint_prelabel(dataset_id: UUID, body: EndpointPrelabelStart, request: Request) -> PrelabelRunResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    require_image_dataset(storage, dataset_id, "Prelabel")
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Custom endpoint prelabel requires a Hub admin, as in Infer")
    preview = _approved_preview(storage, dataset_id, user.user_id, body.preview_id)
    images = _list_all_active_images(storage, dataset_id)
    if not any(image[0] == preview.content_sha256 for image in images):
        raise HTTPException(409, "The preview image was removed from Live; choose an active image and preview again")
    try:
        run_id = prelabel_db.create_prelabel_run(storage.database._pool, uuid4(), dataset_id, user.display_name,
            images, preview.config.model_dump(mode="json"), preview.preview_id)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    row = storage.database.prelabel_run(run_id)
    if row is None:
        raise RuntimeError(f"Created prelabel run disappeared: run_id={run_id}")
    storage.database.record_audit(user.user_id, "prelabel.endpoint_started", dataset_id,
        {"run_id": str(run_id), "preview_id": str(preview.preview_id), "model": preview.config.model})
    return PrelabelRunResponse(**row)


def _approved_preview(storage: StorageContext, dataset_id: UUID, actor_id: UUID, preview_id: UUID) -> PrelabelPreviewRow:
    try:
        preview = get_preview(storage.database._pool, preview_id, dataset_id, actor_id)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    if preview.status != "done" or preview.result is None:
        raise HTTPException(409, f"Preview is not complete: preview_id={preview.preview_id}, status={preview.status}, error={preview.error_msg}")
    try:
        checked_preview_result(preview.result)
        configured_prelabel_endpoint(preview.config)
    except InferError as error:
        raise HTTPException(422, str(error)) from error
    return preview


def _require_prelabel_run(storage: StorageContext, run_id: UUID) -> dict:
    row = storage.database.prelabel_run(run_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"prelabel run does not exist: run_id={str(run_id)!r}",
        )
    return row


def _list_all_active_images(storage: StorageContext, dataset_id: UUID) -> list[tuple[str, str, int, int]]:
    """Loop cursor tới hết, giống cách UI dùng /v1/assets/search — nhưng gọi
    thẳng database.search() ở đây vì đây là việc nội bộ server, không cần
    round-trip qua HTTP với chính mình.

    database.search() trả về theo ALIAS (mỗi lần nộp là 1 dòng, đúng mô hình
    content-addressable của hệ thống) — cùng 1 ảnh nộp 2 lần (khác
    source_system/original_name, cùng content_sha256) cho ra 2 alias. Dedupe
    theo content_sha256 ở đây: prelabel_run_items khoá chính theo sha256 (1
    ảnh chỉ cần OCR 1 lần dù có bao nhiêu alias), không dedupe sẽ vỡ UniqueViolation
    khi tạo run (xác nhận bằng lỗi thật: dataset 6 ảnh nhưng 7 alias)."""
    images: dict[str, tuple[str, str, int, int]] = {}
    cursor: str | None = None
    while True:
        page = storage.database.search(
            SearchRequest(dataset_id=dataset_id, limit=500, cursor=cursor)
        )
        for item in page.items:
            images.setdefault(
                item.content_sha256, (item.content_sha256, item.original_name, item.width, item.height)
            )
        if page.next_cursor is None:
            return list(images.values())
        cursor = page.next_cursor


@router.get("/v1/datasets/{dataset_id}/prelabel/runs", response_model=list[PrelabelRunResponse])
def list_prelabel_runs(dataset_id: UUID, request: Request) -> list[PrelabelRunResponse]:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return [PrelabelRunResponse(**row) for row in storage.database.prelabel_runs(dataset_id)]


@router.get("/v1/prelabel/runs/{run_id}", response_model=PrelabelRunResponse)
def get_prelabel_run(run_id: UUID, request: Request) -> PrelabelRunResponse:
    """UI poll endpoint này để lấy n_done/n_total/status."""
    storage = context(request)
    row = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, row["dataset_id"], min_role="viewer")
    return PrelabelRunResponse(**row)


@router.get("/v1/prelabel/runs/{run_id}/failures", response_model=PrelabelFailuresResponse)
def list_prelabel_failures(
    run_id: UUID, request: Request,
    limit: Annotated[int, Query(ge=1, le=100)], offset: Annotated[int, Query(ge=0)],
) -> PrelabelFailuresResponse:
    storage = context(request)
    row = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, row["dataset_id"], min_role="viewer")
    return prelabel_db.failed_prelabel_items(storage.database._pool, run_id, limit, offset)


@router.post("/v1/prelabel/runs/{run_id}/retry", response_model=PrelabelRunResponse, status_code=201)
def retry_failed_prelabel(run_id: UUID, body: EndpointPrelabelStart, request: Request) -> PrelabelRunResponse:
    storage = context(request)
    source = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, source["dataset_id"])
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Retrying endpoint Prelabel requires a Hub admin")
    preview = _approved_preview(storage, source["dataset_id"], user.user_id, body.preview_id)
    try:
        retried_id = prelabel_db.create_prelabel_retry(storage.database._pool, run_id, uuid4(), user.display_name,
            preview.config, preview.preview_id, preview.content_sha256)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    storage.database.record_audit(user.user_id, "prelabel.retried", source["dataset_id"],
        {"run_id": str(retried_id), "retry_of_run_id": str(run_id), "max_tokens": preview.config.max_tokens})
    return PrelabelRunResponse(**_require_prelabel_run(storage, retried_id))


@router.get("/v1/prelabel/runs/{run_id}/results", response_model=PrelabelResultsResponse)
def list_prelabel_results(
    run_id: UUID, request: Request,
    limit: Annotated[int, Query(ge=1, le=100)], offset: Annotated[int, Query(ge=0)],
) -> PrelabelResultsResponse:
    storage = context(request)
    run = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, run["dataset_id"], min_role="viewer")
    return prelabel_db.completed_prelabel_items(storage.database._pool, run_id, limit, offset)


@router.get("/v1/prelabel/runs/{run_id}/results/{content_sha256}", response_model=InferResult)
def get_prelabel_result(run_id: UUID, content_sha256: Sha256Hex, request: Request) -> InferResult:
    storage = context(request)
    run = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, run["dataset_id"], min_role="viewer")
    key = prelabel_db.completed_prelabel_result_key(storage.database._pool, run_id, content_sha256)
    if key is None:
        raise HTTPException(404, f"No completed Prelabel result for image: run_id={run_id}, content_sha256={content_sha256}")
    content = storage.s3.read_object(storage.s3.bucket, key, storage.settings.max_annotation_bytes, "MAX_ANNOTATION_BYTES")
    return InferResult.model_validate_json(content)


@router.post("/v1/prelabel/runs/{run_id}/cancel", response_model=PrelabelRunResponse)
def cancel_prelabel_run(run_id: UUID, request: Request) -> PrelabelRunResponse:
    """Stop new claims and discard results from requests still in flight."""
    storage = context(request)
    row = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, row["dataset_id"])
    user = current_user(request)
    cancelled_by = user.display_name if user is not None else "internal-service"
    try:
        cancelled = storage.database.cancel_prelabel_run(run_id, cancelled_by)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    if not cancelled:
        raise HTTPException(404, f"Prelabel run disappeared during cancellation: run_id={run_id}")
    return PrelabelRunResponse(**_require_prelabel_run(storage, run_id))


@router.post("/v1/prelabel/runs/{run_id}/pause", response_model=PrelabelRunResponse)
def pause_prelabel_run(run_id: UUID, request: Request) -> PrelabelRunResponse:
    storage = context(request)
    row = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, row["dataset_id"])
    if not storage.database.pause_prelabel_run(run_id):
        current = _require_prelabel_run(storage, run_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "only a pending or running prelabel run can be paused: "
                f"run_id={run_id!s}, status={current['status']!r}"
            ),
        )
    user = current_user(request)
    storage.database.record_audit(
        user.user_id if user is not None else None,
        "prelabel.paused",
        row["dataset_id"],
        {"run_id": str(run_id)},
    )
    return PrelabelRunResponse(**_require_prelabel_run(storage, run_id))


@router.post("/v1/prelabel/runs/{run_id}/resume", response_model=PrelabelRunResponse)
def resume_prelabel_run(run_id: UUID, request: Request) -> PrelabelRunResponse:
    storage = context(request)
    row = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, row["dataset_id"])
    if not storage.database.resume_prelabel_run(run_id):
        current = _require_prelabel_run(storage, run_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Only paused runs or failed publications with saved results can be resumed, and another run cannot be active for the same dataset: "
                f"run_id={run_id!s}, status={current['status']!r}"
            ),
        )
    user = current_user(request)
    storage.database.record_audit(
        user.user_id if user is not None else None,
        "prelabel.resumed",
        row["dataset_id"],
        {"run_id": str(run_id)},
    )
    return PrelabelRunResponse(**_require_prelabel_run(storage, run_id))


@router.post(
    "/v1/prelabel/runs/{run_id}/release",
    response_model=VersionResponse,
    status_code=status.HTTP_201_CREATED,
)
def release_prelabel_run(
    run_id: UUID, body: PrelabelReleaseRequest, request: Request
) -> VersionResponse:
    storage = context(request)
    run = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, run["dataset_id"])
    body = stamp_creator(request, body)
    if run["status"] != "done" or run["annotation_set_id"] is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "prelabel can only be released after every item is resolved and the annotation set is saved: "
                f"run_id={run_id!s}, status={run['status']!r}"
            ),
        )
    if run["dataset_version"] is not None and run["dataset_version"] != body.dataset_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "prelabel run was already released with another version: "
                f"run_id={run_id!s}, dataset_version={run['dataset_version']!r}"
            ),
        )

    user = current_user(request)
    return release_prelabel_version(storage, run_id, body.dataset_version, body.created_by,
        user.user_id if user is not None else None)
