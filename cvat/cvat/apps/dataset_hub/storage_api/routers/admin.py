import secrets
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from storage_api.native_database import NativeDatabaseRoute

from storage_api.auth import CurrentUser, hash_api_key
from storage_api.deps import context, current_user
from storage_api.errors import AnnotationValidationError, ConflictError, NotFoundError
from storage_api.task_contracts import task_contract, template_bytes, validate_records
from storage_api.models import (
    AdminUserResponse,
    PendingVersionReviews,
    CurrentUserResponse,
    TaskInfo,
    UserCreateRequest,
    UserCreateResponse,
    UserUpdateRequest,
    UserLoginSetupRequest,
)
from storage_api.cvat_client import CVATError, CVATRequestError, cvat_account_emails

router = APIRouter(route_class=NativeDatabaseRoute)


@router.post("/v1/admin/users/{user_id}/api-key", response_model=UserCreateResponse)
def rotate_api_key(user_id: UUID, request: Request, response: Response) -> UserCreateResponse:
    admin = _require_admin(request)
    storage = context(request)
    if storage.database.is_annotator(user_id):
        raise HTTPException(403, "Annotator accounts cannot use Dataset Hub API keys")
    raw_key = "dh_" + secrets.token_urlsafe(32)
    try:
        user = storage.database.rotate_api_key(user_id, hash_api_key(raw_key))
    except NotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    storage.database.record_audit(admin.user_id, "user.api_key_rotated", None, {"user_id": str(user_id)})
    response.headers["Cache-Control"] = "no-store"
    return UserCreateResponse(user_id=user.user_id, display_name=user.display_name,
        is_admin=user.is_admin, api_key=raw_key)


@router.post("/v1/me/cvat-link", response_model=CurrentUserResponse)
def link_cvat_identity(request: Request) -> CurrentUserResponse:
    """Require both a verified CVAT session and the existing Hub API token."""
    user = current_user(request)
    cvat_user_id = getattr(request.state, "cvat_user_id", None)
    if user is None or not isinstance(cvat_user_id, int):
        raise HTTPException(status_code=403, detail="Linking requires a CVAT session and the existing Hub API key")
    try:
        context(request).database.link_cvat_user(user.user_id, cvat_user_id)
    except CVATError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    context(request).database.record_audit(user.user_id, "user.cvat_linked", None, {"cvat_user_id": cvat_user_id})
    return CurrentUserResponse(user_id=user.user_id, display_name=user.display_name, is_admin=user.is_admin)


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
        storage.database.create_password_user(new_user_id, body.display_name, hash_api_key(raw_key),
                                              body.is_admin, body.username, body.password, body.email, body.is_annotator)
    except ConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except CVATRequestError as error:
        raise HTTPException(status_code=422 if error.status_code == 400 else 502, detail=str(error)) from error
    except CVATError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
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
        api_key=None if body.is_annotator else raw_key,
        is_annotator=body.is_annotator,
    )


@router.post("/v1/admin/users/{user_id}/password-login", status_code=204)
def setup_password_login(user_id: UUID, body: UserLoginSetupRequest, request: Request) -> None:
    admin = _require_admin(request)
    storage = context(request)
    try:
        storage.database.setup_password_login(user_id, body.username, body.password, body.email)
    except NotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except CVATRequestError as error:
        raise HTTPException(status_code=422 if error.status_code == 400 else 502, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except CVATError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    storage.database.record_audit(admin.user_id, "user.password_login_enabled", None, {
        "user_id": str(user_id), "username": body.username,
    })


@router.get("/v1/admin/users", response_model=list[AdminUserResponse])
def list_users(request: Request) -> list[AdminUserResponse]:
    _require_admin(request)
    return with_emails(context(request).database.list_users())


def with_emails(rows: list) -> list[AdminUserResponse]:
    emails = cvat_account_emails([row["cvat_user_id"] for row in rows if row["cvat_user_id"] is not None])
    return [AdminUserResponse(**row, email=emails.get(row["cvat_user_id"])) for row in rows]


@router.patch("/v1/admin/users/{user_id}", response_model=AdminUserResponse)
def update_user(user_id: UUID, body: UserUpdateRequest, request: Request) -> AdminUserResponse:
    admin = _require_admin(request)
    storage = context(request)
    try:
        storage.database.update_user(user_id, body.display_name, body.is_admin, body.is_annotator, body.email)
    except CVATRequestError as error:
        raise HTTPException(status_code=422 if error.status_code == 400 else 502, detail=str(error)) from error
    except CVATError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    storage.database.record_audit(
        admin.user_id,
        "user.updated",
        None,
        {"user_id": str(user_id), "display_name": body.display_name, "is_admin": body.is_admin,
         **({"email": body.email} if body.email is not None else {})},
    )
    updated = next(
        (row for row in storage.database.list_users() if row["user_id"] == user_id),
        None,
    )
    if updated is None:
        raise RuntimeError(f"updated user disappeared: user_id={str(user_id)!r}")
    return with_emails([updated])[0]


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
        storage.database.disable_user(user_id, admin.user_id)
    except CVATError as error:
        # Hub đã commit trước khi gọi CVAT, nên tới đây tài khoản CHẮC CHẮN đã
        # mất quyền ở Hub; chỉ phần khoá bên CVAT còn dở. Nói rõ để admin biết
        # bấm Xoá lại là chạy tiếp, không phải làm lại từ đầu.
        storage.database.record_audit(admin.user_id, "user.disable_cvat_failed", None, {
            "user_id": str(user_id), "error": str(error),
        })
        raise HTTPException(
            status_code=502,
            detail=f"Hub access is revoked but CVAT lockout did not finish; retry to complete it: {error}",
        ) from error
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    storage.database.record_audit(
        admin.user_id,
        "user.disabled",
        None,
        {"user_id": str(user_id), "transferred_to": str(admin.user_id)},
    )


# ── Từ vựng nhãn ───────────────────────────────────────────────────────────────
@router.get("/v1/tasks", response_model=list[TaskInfo])
def list_tasks(request: Request) -> list[TaskInfo]:
    """Từ vựng để UI dựng bộ chọn nhãn: mỗi task kèm những định dạng hợp lệ và
    cardinality của chúng (COCO là một file chung, YOLO là một file mỗi ảnh)."""
    return [TaskInfo(**row, annotation_contract=task_contract(row["task"])) for row in context(request).database.task_catalog()]


@router.get("/v1/tasks/{task}/template")
def download_label_template(task: str, request: Request) -> Response:
    """Download a server-validated example for the selected task."""
    try:
        contract = task_contract(task)
        context(request).database.assert_task_accepts_format(task, contract.example_format)
    except AnnotationValidationError as error:
        raise HTTPException(422, str(error)) from error
    content, filename, media_type = template_bytes(task)
    validate_records(content, task, contract.example_format)
    return Response(content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/v1/admin/version-reviews", response_model=PendingVersionReviews)
def pending_version_reviews(request: Request, offset: Annotated[int, Query(ge=0)], limit: Annotated[int, Query(ge=1, le=100)]) -> PendingVersionReviews:
    """All admins share the same outstanding version approvals."""
    _require_admin(request)
    return context(request).database.pending_version_reviews(offset, limit)
