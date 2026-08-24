"""Trạng thái dùng chung + auth helpers cho mọi router.

Tách khỏi app.py để routers/*.py import được mà không vòng lặp import với
app.py (nơi khởi tạo FastAPI() và include các router này).
"""

from dataclasses import dataclass
from typing import Annotated, cast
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


def require_owner(storage: StorageContext, request: Request, dataset_id: UUID) -> dict:
    """404 nếu dataset không tồn tại, 403 nếu tồn tại nhưng caller không phải
    chủ sở hữu/admin. Trả về row đã đọc để caller không phải query lại lần
    hai — mọi route gọi hàm này đều cần đọc dataset ngay sau khi kiểm quyền.

    user is None (caller nội bộ, X-Service-Key): coi như được phép, giữ đúng
    hành vi require_dataset() cũ không phân biệt ai gọi — service credential
    đã được middleware xác thực riêng, không cần kiểm ownership thêm."""
    row = storage.database.dataset(dataset_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"dataset does not exist: dataset_id={dataset_id!r}",
        )
    user = current_user(request)
    if user is not None and not user.is_admin and row["owner_id"] != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="not permitted to access this dataset",
        )
    return row


def require_blob_access(storage: StorageContext, request: Request, content_sha256: bytes) -> None:
    """Tầng CAS (blobs/images) cố ý KHÔNG gắn với 1 owner — cùng nội dung ảnh
    có thể được nhiều dataset của nhiều user khác nhau alias tới, đó là chủ
    đích của dedup content-addressed. Quyền đọc vì vậy không so với owner của
    MỘT dataset, mà kiểm "user hiện tại sở hữu ÍT NHẤT MỘT dataset đang alias
    content_sha256 này" — xem db/auth.py::user_can_read_blob."""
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
