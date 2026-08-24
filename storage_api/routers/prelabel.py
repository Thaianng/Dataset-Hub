from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, status

from storage_api.deps import StorageContext, context, require_owner
from storage_api.models import PrelabelRunCreateRequest, PrelabelRunResponse, SearchRequest

router = APIRouter()


# ── Prelabel runs: chạy IDP-Prelabel-Pipeline hàng loạt trên ảnh dataset ───────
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


@router.post(
    "/v1/datasets/{dataset_id}/prelabel/run",
    response_model=PrelabelRunResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_prelabel_run(
    dataset_id: UUID, body: PrelabelRunCreateRequest, request: Request
) -> PrelabelRunResponse:
    """Liệt kê MỌI ảnh active của dataset, ghi 1 run + N item ('pending').
    Thread nền (storage_api/prelabel_worker.py) tự nhặt và xử lý — xem đó để
    biết toàn bộ luồng: gọi IDP-Prelabel-Pipeline qua HTTP, gộp COCO, freeze
    version mới."""
    storage = context(request)
    require_owner(storage, request, dataset_id)
    if storage.database.active_prelabel_run_for_dataset(dataset_id) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"dataset already has an active prelabel run: dataset_id={str(dataset_id)!r}",
        )
    images = _list_all_active_images(storage, dataset_id)
    if not images:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"dataset has no active images to prelabel: dataset_id={str(dataset_id)!r}",
        )
    run_id = uuid4()
    storage.database.create_prelabel_run(run_id, dataset_id, body.created_by, images)
    row = storage.database.prelabel_run(run_id)
    assert row is not None
    return PrelabelRunResponse(**row)


@router.get("/v1/datasets/{dataset_id}/prelabel/runs", response_model=list[PrelabelRunResponse])
def list_prelabel_runs(dataset_id: UUID, request: Request) -> list[PrelabelRunResponse]:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    return [PrelabelRunResponse(**row) for row in storage.database.prelabel_runs(dataset_id)]


@router.get("/v1/prelabel/runs/{run_id}", response_model=PrelabelRunResponse)
def get_prelabel_run(run_id: UUID, request: Request) -> PrelabelRunResponse:
    """UI poll endpoint này để lấy n_done/n_total/status."""
    storage = context(request)
    row = storage.database.prelabel_run(run_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"prelabel run does not exist: run_id={str(run_id)!r}",
        )
    require_owner(storage, request, row["dataset_id"])
    return PrelabelRunResponse(**row)
