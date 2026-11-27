from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, status
from storage_api.native_database import NativeDatabaseRoute

from storage_api.deps import StorageContext, context, current_user, require_owner, require_image_dataset
from storage_api.models import PiiScanItemResponse, PiiScanRunResponse, SearchRequest

router = APIRouter(route_class=NativeDatabaseRoute)


# ── PII scan runs: quét toàn bộ ảnh dataset qua vision LLM tìm PII (SEC-07) ──
def _list_all_active_images(storage: StorageContext, dataset_id: UUID) -> list[tuple[str, str]]:
    """Cùng logic dedupe theo content_sha256 như prelabel
    (routers/prelabel.py::_list_all_active_images) — pii_scan_run_items khoá
    chính theo sha256, 1 ảnh chỉ cần quét 1 lần dù có bao nhiêu alias."""
    images: dict[str, tuple[str, str]] = {}
    cursor: str | None = None
    while True:
        page = storage.database.search(
            SearchRequest(dataset_id=dataset_id, limit=500, cursor=cursor)
        )
        for item in page.items:
            images.setdefault(item.content_sha256, (item.content_sha256, item.original_name))
        if page.next_cursor is None:
            return list(images.values())
        cursor = page.next_cursor


@router.post(
    "/v1/datasets/{dataset_id}/pii-scan/run",
    response_model=PiiScanRunResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_pii_scan_run(dataset_id: UUID, request: Request) -> PiiScanRunResponse:
    """Liệt kê MỌI ảnh active của dataset, ghi 1 run + N item ('pending').
    Thread nền (storage_api/pii_scan_worker.py) tự nhặt và xử lý — gọi vision
    LLM song song (concurrency cấu hình ở Settings.pii_scan_concurrency)."""
    storage = context(request)
    require_owner(storage, request, dataset_id)
    require_image_dataset(storage, dataset_id, "Quét PII")
    user = current_user(request)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="starting a pii scan requires an authenticated user, not a service credential",
        )
    if storage.database.active_pii_scan_run_for_dataset(dataset_id) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"dataset already has an active pii scan run: dataset_id={str(dataset_id)!r}",
        )
    images = _list_all_active_images(storage, dataset_id)
    if not images:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"dataset has no active images to scan: dataset_id={str(dataset_id)!r}",
        )
    run_id = uuid4()
    storage.database.create_pii_scan_run(run_id, dataset_id, user.user_id, images)
    row = storage.database.pii_scan_run(run_id)
    assert row is not None
    return PiiScanRunResponse(**row)


@router.get("/v1/datasets/{dataset_id}/pii-scan/runs", response_model=list[PiiScanRunResponse])
def list_pii_scan_runs(dataset_id: UUID, request: Request) -> list[PiiScanRunResponse]:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return [PiiScanRunResponse(**row) for row in storage.database.pii_scan_runs(dataset_id)]


@router.get("/v1/pii-scan/runs/{run_id}", response_model=PiiScanRunResponse)
def get_pii_scan_run(run_id: UUID, request: Request) -> PiiScanRunResponse:
    """UI poll endpoint này để lấy n_done/n_total/n_flagged/status."""
    storage = context(request)
    row = storage.database.pii_scan_run(run_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"pii scan run does not exist: run_id={str(run_id)!r}",
        )
    require_owner(storage, request, row["dataset_id"], min_role="viewer")
    return PiiScanRunResponse(**row)


@router.get("/v1/pii-scan/runs/{run_id}/items", response_model=list[PiiScanItemResponse])
def list_pii_scan_items(run_id: UUID, request: Request) -> list[PiiScanItemResponse]:
    """Chi tiết từng ảnh — UI mở rộng để xem danh sách ảnh bị gắn cờ PII."""
    storage = context(request)
    row = storage.database.pii_scan_run(run_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"pii scan run does not exist: run_id={str(run_id)!r}",
        )
    require_owner(storage, request, row["dataset_id"], min_role="viewer")
    return [PiiScanItemResponse(**item) for item in storage.database.pii_scan_run_items(run_id)]


@router.post("/v1/pii-scan/runs/{run_id}/cancel", response_model=PiiScanRunResponse)
def cancel_pii_scan_run(run_id: UUID, request: Request) -> PiiScanRunResponse:
    """Không có provider session để huỷ (chat completions là 1 call đồng bộ,
    khác cancel_prelabel_run) — chỉ cần đổi status, worker tự kiểm lại trước
    khi ghi kết quả (xem pii_scan_worker.py::_process_item)."""
    storage = context(request)
    row = storage.database.pii_scan_run(run_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"pii scan run does not exist: run_id={str(run_id)!r}",
        )
    require_owner(storage, request, row["dataset_id"])
    user = current_user(request)
    cancelled_by = user.display_name if user is not None else "internal-service"
    try:
        storage.database.cancel_pii_scan_run(run_id, cancelled_by)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    updated = storage.database.pii_scan_run(run_id)
    assert updated is not None
    return PiiScanRunResponse(**updated)
