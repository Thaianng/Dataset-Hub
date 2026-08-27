"""Trạng thái dùng chung + auth helpers cho mọi router.

Tách khỏi app.py để routers/*.py import được mà không vòng lặp import với
app.py (nơi khởi tạo FastAPI() và include các router này).
"""

from dataclasses import dataclass
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import HTTPException, Path, Request, status

from storage_api.auth import CurrentUser
from storage_api.database import DatabaseConnector
from storage_api.errors import NotFoundError
from storage_api.iceberg import IcebergConnector
from storage_api.models import DatasetResponse
from storage_api.s3 import S3Connector
from storage_api.settings import Settings

Sha256Path = Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")]

DatasetRole = Literal["viewer", "editor"]


@dataclass(frozen=True)
class StorageContext:
    settings: Settings
    database: DatabaseConnector
    s3: S3Connector
    iceberg: IcebergConnector


def context(request: Request) -> StorageContext:
    return cast(StorageContext, request.app.state.storage)


def current_user(request: Request) -> CurrentUser | None:
    """None nghĩa là caller nội bộ (X-Service-Key) — không đại diện 1 user,
    xem middleware `authenticate` trong app.py. Route công khai
    (PUBLIC_PATH_PREFIXES) không set request.state.current_user gì cả nên
    cũng trả None ở đây, nhưng những route đó không gọi hàm này."""
    return cast(CurrentUser | None, getattr(request.state, "current_user", None))


def require_dataset(storage: StorageContext, dataset_id: UUID) -> None:
    try:
        storage.database.require_dataset(dataset_id)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


def require_owner(
    storage: StorageContext,
    request: Request,
    dataset_id: UUID,
    min_role: DatasetRole = "editor",
) -> dict:
    """404 nếu dataset không tồn tại, 403 nếu tồn tại nhưng caller không đủ
    quyền. Trả về row đã đọc để caller không phải query lại lần hai — mọi
    route gọi hàm này đều cần đọc dataset ngay sau khi kiểm quyền.

    user is None (caller nội bộ, X-Service-Key): coi như được phép, giữ đúng
    hành vi require_dataset() cũ không phân biệt ai gọi — service credential
    đã được middleware xác thực riêng, không cần kiểm ownership thêm.

    min_role phân biệt route CHỈ ĐỌC (viewer đủ quyền) khỏi route SỬA state
    (cần editor trở lên) — mặc định "editor" giữ nguyên hành vi trước khi có
    bảng dataset_members: owner/admin luôn qua; member không có dòng ở
    dataset_members bị 403 y hệt trước đây. Việc XOÁ dataset và quản lý
    dataset_members không gọi hàm này — hai việc đó luôn đòi owner/admin
    tường minh, editor không đủ (xem routers/datasets.py)."""
    row = storage.database.dataset(dataset_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"dataset does not exist: dataset_id={dataset_id!r}",
        )
    user = current_user(request)
    if user is None or user.is_admin or row["owner_id"] == user.user_id:
        return row
    member_role = storage.database.dataset_member_role(dataset_id, user.user_id)
    if member_role is None or (min_role == "editor" and member_role != "editor"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="not permitted to access this dataset",
        )
    return row


def require_blob_access(storage: StorageContext, request: Request, content_sha256: bytes) -> None:
    """Authorize CAS content through an owned or shared active dataset alias."""
    user = current_user(request)
    if user is None or user.is_admin:
        return
    if not storage.database.user_can_read_blob(content_sha256, user.user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="not permitted to access this image",
        )


def describe_dataset(storage: StorageContext, dataset_id: UUID) -> DatasetResponse:
    row = storage.database.dataset(dataset_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"dataset does not exist: dataset_id={str(dataset_id)!r}",
        )
    return DatasetResponse(**row)
