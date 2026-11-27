"""Trạng thái dùng chung + auth helpers cho mọi router.

Tách khỏi app.py để routers/*.py import được mà không vòng lặp import với
app.py (nơi khởi tạo FastAPI() và include các router này).
"""

from dataclasses import dataclass
from typing import Annotated, Literal, TypeVar, cast
from uuid import UUID

from fastapi import HTTPException, Path, Request, status

from storage_api.auth import CurrentUser
from storage_api.database import DatabaseConnector
from storage_api.iceberg import IcebergConnector
from storage_api.models import (
    AnnotationCommitRequest,
    DatasetResponse,
    FreezeVersionRequest,
    IngestSourceCreateRequest,
    PdfSplitRequest,
    PrelabelReleaseRequest,
)
from storage_api.s3 import S3Connector
from storage_api.settings import Settings

Sha256Path = Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")]

DatasetRole = Literal["viewer", "editor"]

# Mọi request model mang một cái tên "người thực hiện" vào dữ liệu qua route
# HTTP user-facing. TypeVar RÀNG BUỘC (liệt kê tên, không phải bound=BaseModel):
# stamp_creator() trả về đúng kiểu đã nhận, và một model không có field
# created_by thì không lọt vào đây được — model_copy(update=...) trên model như
# thế sẽ âm thầm gắn thêm một attribute rác thay vì báo lỗi.
#
# KHÔNG có AutoLabelCommitRequest/ParquetSplitRequest ở đây: hai route dùng
# chúng nằm trong SERVICE_PATH_PREFIXES (chỉ NiFi gọi được, current_user luôn
# None) nên không có danh tính nào để đóng dấu — created_by của chúng đến từ
# ingest_sources.created_by, tức là user đã đăng ký nguồn.
CreatorStamped = TypeVar(
    "CreatorStamped",
    AnnotationCommitRequest,
    FreezeVersionRequest,
    IngestSourceCreateRequest,
    PdfSplitRequest,
    PrelabelReleaseRequest,
)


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


def actor_name(request: Request) -> str:
    """Tên người thực hiện request, lấy từ API key đã xác thực.

    Nguồn gốc dữ liệu phải tra ngược được về một user thật trong bảng `users`,
    nên đây là NGUỒN DUY NHẤT cho mọi field created_by đi vào dữ liệu qua HTTP.
    403 (không phải im lặng ghi một cái tên mặc định) khi caller là service
    credential: X-Service-Key không đại diện cho ai, và một version/nhãn không
    có người tạo thật thì vết truy xuất coi như mất. Cùng cách xử lý với
    routers/pii_scan.py::start_pii_scan_run và routers/datasets.py::create_dataset.
    """
    user = current_user(request)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="this action requires an authenticated user, not a service credential",
        )
    return user.display_name


def stamp_creator(request: Request, body: CreatorStamped) -> CreatorStamped:
    """Ghi đè created_by do client khai bằng danh tính đã xác thực.

    Ghi đè chứ không từ chối khi hai giá trị lệch nhau: client cũ (CLI trong
    repo này, script của người dùng) vẫn gửi created_by lên và không có lý do
    để 422 chúng — giá trị đúng luôn suy ra được từ chính API key. Xem
    models.py::CreatorName để biết vì sao field không bị xoá hẳn khỏi model.
    """
    return body.model_copy(update={"created_by": actor_name(request)})


def require_image_dataset(storage: StorageContext, dataset_id: UUID, action: str) -> None:
    """409 cho dataset audio ở những luồng chỉ hiểu ảnh (CVAT, prelabel, PII,
    training). Các luồng đó đọc image_aliases mà không join `images`, nên
    phải chặn ở cửa thay vì để chúng gặp file ghi âm giữa chừng."""
    if storage.database.dataset_media_kind(dataset_id) != "image":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{action} chỉ hỗ trợ dataset ảnh; dataset này chứa audio: dataset_id={dataset_id}",
        )


def require_owner(
    storage: StorageContext,
    request: Request,
    dataset_id: UUID,
    min_role: DatasetRole = "editor",
) -> dict:
    """404 nếu dataset không tồn tại, 403 nếu tồn tại nhưng caller không đủ
    quyền. Trả về row đã đọc để caller không phải query lại lần hai — mọi
    route gọi hàm này đều cần đọc dataset ngay sau khi kiểm quyền.

    user is None (caller nội bộ, X-Service-Key): coi như được phép — service
    credential đã được middleware xác thực riêng, không cần kiểm ownership
    thêm.

    Đây là cửa DUY NHẤT để một route uỷ quyền theo dataset. Từng có một helper
    require_dataset() chỉ kiểm "bộ này có tồn tại không" và
    routers/uploads.py dùng nó, khiến bất kỳ user nào cũng đổ được byte vào
    landing của bộ người khác — helper đó đã bị bỏ hẳn thay vì để lại một lựa
    chọn yếu hơn nằm sẵn đó cho route sau dùng nhầm. Route chỉ cần biết bộ có
    tồn tại thì dùng min_role="viewer".

    min_role phân biệt route CHỈ ĐỌC (viewer đủ quyền) khỏi route SỬA state
    (cần editor trở lên) — mặc định "editor" giữ nguyên hành vi trước khi có
    bảng dataset_members: owner/admin luôn qua; member không có dòng ở
    dataset_members bị 403 y hệt trước đây. Việc XOÁ dataset và quản lý
    dataset_members không gọi hàm này — hai việc đó luôn đòi owner/admin
    tường minh, editor không đủ (xem routers/datasets.py).

    dataset_access() chứ KHÔNG phải dataset(): hàm này chạy trên mọi route đã
    uỷ quyền, còn dataset() kéo theo view dataset_readiness vốn quét lại toàn
    lake mỗi lần đọc — xem db/datasets.py::dataset_access. Route cần metadata
    đầy đủ tự gọi describe_dataset() sau đó, và trả tiền cho view đúng một lần
    thay vì hai."""
    row = storage.database.dataset_access(dataset_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"dataset does not exist: dataset_id={dataset_id!r}",
        )
    scoped = current_user(request)
    if scoped is not None and scoped.dataset_scope is not None:
        # A training run token reads only its pinned datasets, even when its owner is an admin.
        if min_role != "viewer" or dataset_id not in scoped.dataset_scope:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="training run token cannot access this dataset")
        return row
    if min_role == "editor":
        if storage.database.cvat_assignment_deletion(dataset_id) is not None:
            raise HTTPException(409, "Assignment deletion is pending; resume Xóa phân công before changing dataset data")
        pending = storage.database.working_state(dataset_id).reverting_to
        if pending is not None:
            if pending.startswith("@update/"):
                raise HTTPException(409, "Dataset update is pending; resume it in Data > Update images and labels")
            raise HTTPException(409, "Dataset is reverting; resume the revert in Versions before changing data")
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
    if user is not None and user.dataset_scope is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="training run token cannot read images directly")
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
