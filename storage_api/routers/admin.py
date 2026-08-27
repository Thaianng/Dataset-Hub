import secrets
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, status

from storage_api.auth import CurrentUser, hash_api_key
from storage_api.deps import StorageContext, context, current_user
from storage_api.errors import ConflictError, NotFoundError
from storage_api.models import (
    AdminUserResponse,
    CurrentUserResponse,
    PrelabelConfigResponse,
    PrelabelConfigUpdateRequest,
    TaskInfo,
    UserCreateRequest,
    UserCreateResponse,
    UserUpdateRequest,
)
from storage_api.prelabel_coco import PrelabelResponseSchema

router = APIRouter()


def _require_admin(request: Request) -> CurrentUser:
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin only")
    return user


@router.get("/v1/me", response_model=CurrentUserResponse)
def get_current_user(request: Request) -> CurrentUserResponse:
    """UI gọi 1 lần sau khi dán API key — dùng is_admin để quyết định hiện
    hay ẩn link tới trang cấu hình provider prelabel."""
    user = current_user(request)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="this route requires a per-user X-API-Key, not a service credential",
        )
    return CurrentUserResponse(user_id=user.user_id, display_name=user.display_name, is_admin=user.is_admin)


# ── Admin: quản lý user con ─────────────────────────────────────────────────────
@router.post(
    "/v1/admin/users",
    response_model=UserCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_user(body: UserCreateRequest, request: Request) -> UserCreateResponse:
    admin = _require_admin(request)
    storage = context(request)
    raw_key = "dh_" + secrets.token_urlsafe(32)
    new_user_id = uuid4()
    try:
        storage.database.create_user(
            new_user_id, body.display_name, hash_api_key(raw_key), body.is_admin
        )
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    storage.database.record_audit(
        admin.user_id,
        "user.created",
        None,
        {"display_name": body.display_name, "is_admin": body.is_admin},
    )
    return UserCreateResponse(
        user_id=new_user_id,
        display_name=body.display_name,
        is_admin=body.is_admin,
        api_key=raw_key,
    )


@router.get("/v1/admin/users", response_model=list[AdminUserResponse])
def list_users(request: Request) -> list[AdminUserResponse]:
    _require_admin(request)
    return [AdminUserResponse(**row) for row in context(request).database.list_users()]


@router.patch("/v1/admin/users/{user_id}", response_model=AdminUserResponse)
def update_user(user_id: UUID, body: UserUpdateRequest, request: Request) -> AdminUserResponse:
    admin = _require_admin(request)
    storage = context(request)
    try:
        storage.database.update_user(user_id, body.display_name, body.is_admin)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    storage.database.record_audit(
        admin.user_id,
        "user.updated",
        None,
        {"user_id": str(user_id), "display_name": body.display_name, "is_admin": body.is_admin},
    )
    updated = next(
        (row for row in storage.database.list_users() if row["user_id"] == user_id),
        None,
    )
    if updated is None:
        raise RuntimeError(f"updated user disappeared: user_id={str(user_id)!r}")
    return AdminUserResponse(**updated)


@router.delete("/v1/admin/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: UUID, request: Request) -> None:
    admin = _require_admin(request)
    if user_id == admin.user_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="cannot disable the user associated with the current API key",
        )
    storage = context(request)
    try:
        storage.database.disable_user(user_id)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    storage.database.record_audit(
        admin.user_id,
        "user.disabled",
        None,
        {"user_id": str(user_id)},
    )


# ── Từ vựng nhãn ───────────────────────────────────────────────────────────────
@router.get("/v1/tasks", response_model=list[TaskInfo])
def list_tasks(request: Request) -> list[TaskInfo]:
    """Từ vựng để UI dựng bộ chọn nhãn: mỗi task kèm những định dạng hợp lệ và
    cardinality của chúng (COCO là một file chung, YOLO là một file mỗi ảnh)."""
    return [TaskInfo(**row) for row in context(request).database.task_catalog()]


# ── Provider prelabel: đổi URL/schema qua UI, không cần restart ────────────────
def _prelabel_config_response(storage: StorageContext) -> PrelabelConfigResponse:
    row = storage.database.prelabel_config()
    if row is None:
        # Chưa từng seed — chỉ xảy ra nếu gọi API trước khi lifespan chạy
        # xong seed_prelabel_config_from_settings(), thực tế không xảy ra vì
        # seed chạy trước khi app nhận request nào. Báo lỗi rõ thay vì 500 mơ hồ.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="prelabel config chưa được khởi tạo, thử lại sau khi server khởi động xong",
        )
    return PrelabelConfigResponse(**row)


@router.get("/v1/admin/prelabel-config", response_model=PrelabelConfigResponse)
def get_prelabel_config(request: Request) -> PrelabelConfigResponse:
    _require_admin(request)
    return _prelabel_config_response(context(request))


@router.put("/v1/admin/prelabel-config", response_model=PrelabelConfigResponse)
def update_prelabel_config(body: PrelabelConfigUpdateRequest, request: Request) -> PrelabelConfigResponse:
    """Có hiệu lực từ tick prelabel TIẾP THEO — worker đọc lại config này đầu
    mỗi _tick(), không phải mỗi item, xem prelabel_worker.py::_load_runtime_config.
    Một run đang chạy dở KHÔNG bị đổi provider giữa chừng."""
    user = _require_admin(request)
    storage = context(request)
    schema = PrelabelResponseSchema(
        page_path=body.response_page_path,
        chunks_field=body.response_chunks_field,
        tables_field=body.response_tables_field,
        objects_field=body.response_objects_field,
        id_field=body.response_id_field,
        label_field=body.response_label_field,
        bbox_field=body.response_bbox_field,
        content_field=body.response_content_field,
        content_html_field=body.response_content_html_field,
        reading_order_field=body.response_reading_order_field,
        score_field=body.response_score_field,
    )
    row = storage.database.update_prelabel_config(
        base_url=body.base_url,
        concurrency=body.concurrency,
        poll_interval_seconds=body.poll_interval_seconds,
        submit_timeout_seconds=body.submit_timeout_seconds,
        session_timeout_seconds=body.session_timeout_seconds,
        schema=schema,
        updated_by=user.display_name,
    )
    return PrelabelConfigResponse(**row)
