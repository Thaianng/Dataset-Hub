from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status

from storage_api.deps import context, current_user, describe_dataset, require_owner
from storage_api.errors import ConflictError, NotFoundError
from storage_api.models import (
    ActivitySearchResponse,
    DatasetCreateRequest,
    DatasetResponse,
    DatasetSearchRequest,
    DatasetSearchResponse,
    DatasetUpdateRequest,
    VersionResponse,
)
from storage_api.versioning import describe_version

router = APIRouter()


# ── Metadata mức bộ dữ liệu ────────────────────────────────────────────────────
@router.post(
    "/v1/datasets",
    response_model=DatasetResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_dataset(body: DatasetCreateRequest, request: Request) -> DatasetResponse:
    storage = context(request)
    user = current_user(request)
    # user is None (service credential nội bộ) không tạo dataset qua route
    # này trong luồng hiện tại — vẫn yêu cầu danh tính rõ ràng thay vì đoán
    # một owner mặc định, tránh dataset "vô chủ".
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="creating a dataset requires an authenticated user, not a service credential",
        )
    try:
        storage.database.create_dataset(body, owner_id=user.user_id)
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return describe_dataset(storage, body.dataset_id)


@router.get("/v1/datasets/{dataset_id}", response_model=DatasetResponse)
def get_dataset(dataset_id: UUID, request: Request) -> DatasetResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    return describe_dataset(storage, dataset_id)


@router.patch("/v1/datasets/{dataset_id}", response_model=DatasetResponse)
def update_dataset(
    dataset_id: UUID,
    body: DatasetUpdateRequest,
    request: Request,
) -> DatasetResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    user = current_user(request)
    if body.new_owner_display_name is not None and (user is None or not user.is_admin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="only an admin can transfer dataset ownership",
        )
    try:
        storage.database.update_dataset(dataset_id, body)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return describe_dataset(storage, dataset_id)


@router.delete("/v1/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(dataset_id: UUID, request: Request) -> None:
    # Chỉ xoá registry (annotation_sets, image_aliases, ingest_*, versions) của
    # dataset này. blobs/images KHÔNG bị đụng — content-addressed, có thể đang
    # được dataset khác tham chiếu. Việc thu hồi nội dung đã rơi về 0 tham
    # chiếu là của scripts/collect_garbage.py, không phải của endpoint này.
    storage = context(request)
    require_owner(storage, request, dataset_id)
    try:
        storage.database.delete_dataset(dataset_id)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    # PostgreSQL TRƯỚC, Iceberg SAU — thứ tự này không đổi được. Ngược lại,
    # nếu xoá partition xong rồi transaction SQL mới hỏng, dataset vẫn còn
    # trong registry nhưng `dataset_versions` của nó trỏ vào snapshot không
    # còn member: /members trả rỗng, không ai biết vì sao. Theo thứ tự này,
    # hỏng ở bước Iceberg chỉ để lại một partition không ai đọc được — GC đã
    # tự lọc ra (db/garbage.py::live_dataset_ids) nên vô hại, và lần xoá
    # dataset sau hoặc maintain_iceberg.py dọn nốt.
    storage.iceberg.delete_dataset_state(str(dataset_id))


@router.post("/v1/datasets/search", response_model=DatasetSearchResponse)
def search_datasets(body: DatasetSearchRequest, request: Request) -> DatasetSearchResponse:
    """Hàng đợi công việc: ready là đủ nhãn, các trạng thái còn lại là thiếu dữ
    liệu. Cách ly thật nằm trong SQL (db/datasets.py::search_datasets), không
    chỉ ở đây — requester_id=None (admin/service) mới thấy MỌI dataset."""
    storage = context(request)
    user = current_user(request)
    requester_id = None if user is None or user.is_admin else user.user_id
    rows, total = storage.database.search_datasets(body, requester_id)
    return DatasetSearchResponse(
        items=[DatasetResponse(**row) for row in rows],
        total=total,
    )


@router.get("/v1/datasets/{dataset_id}/versions", response_model=list[VersionResponse])
def list_dataset_versions(dataset_id: UUID, request: Request) -> list[VersionResponse]:
    """Version của một dataset, tra theo UUID. Endpoint `/v1/versions/{name}` cũ
    không dùng được cho slug kiểu `vtsai/road-signs`: dấu `/` đã encode vẫn bị
    tách thành hai path segment nên rơi nhầm sang route hai đoạn."""
    storage = context(request)
    require_owner(storage, request, dataset_id)
    return [
        describe_version(row)
        for row in storage.database.versions_by_dataset(dataset_id)
    ]


@router.get("/v1/datasets/{dataset_id}/activity", response_model=ActivitySearchResponse)
def get_dataset_activity(
    dataset_id: UUID,
    request: Request,
    limit: int = 50,
    offset: int = 0,
) -> ActivitySearchResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id)
    rows, total = storage.database.dataset_activity(dataset_id, limit, offset)
    return ActivitySearchResponse(items=rows, total=total)
