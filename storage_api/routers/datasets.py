import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status

from storage_api.deps import (
    StorageContext,
    context,
    current_user,
    describe_dataset,
    require_owner,
)
from storage_api.errors import ConflictError, NotFoundError
from storage_api.garbage import collect_orphan_blobs_among
from storage_api.labelstudio_client import (
    LabelStudioClientError,
)
from storage_api.labelstudio_client import (
    delete_project as delete_labelstudio_project,
)
from storage_api.labelstudio_sync import labelstudio_config
from storage_api.models import (
    ActivitySearchResponse,
    AuditLogResponse,
    DatasetCreateRequest,
    DatasetMemberResponse,
    DatasetMemberUpsertRequest,
    DatasetResponse,
    DatasetSearchRequest,
    DatasetSearchResponse,
    DatasetUpdateRequest,
    PublishRequestResponse,
    PublishReviewRequest,
    PurgeResult,
    VersionResponse,
)
from storage_api.versioning import describe_version

logger = logging.getLogger(__name__)

router = APIRouter()


def _require_owner_or_admin(storage: StorageContext, request: Request, dataset_id: UUID) -> dict:
    """require_owner() mặc định (min_role="editor") đã cho owner/admin/editor
    đi qua — xoá dataset và quản lý dataset_members phải CHẶT HƠN editor, nên
    sau khi xác nhận dataset tồn tại và caller không phải viewer, kiểm thêm
    tường minh owner_id/is_admin ở đây để loại editor, cùng mẫu field-level
    check đã có ở update_dataset() cho new_owner_display_name."""
    row = require_owner(storage, request, dataset_id)
    user = current_user(request)
    if user is not None and not user.is_admin and row["owner_id"] != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="only the dataset owner or an admin can perform this action",
        )
    return row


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
    storage.database.record_audit(
        user.user_id, "dataset.created", body.dataset_id, {"slug": body.slug}
    )
    return describe_dataset(storage, body.dataset_id)


@router.get("/v1/datasets/{dataset_id}", response_model=DatasetResponse)
def get_dataset(dataset_id: UUID, request: Request) -> DatasetResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return describe_dataset(storage, dataset_id)


@router.patch("/v1/datasets/{dataset_id}", response_model=DatasetResponse)
def update_dataset(
    dataset_id: UUID,
    body: DatasetUpdateRequest,
    request: Request,
) -> DatasetResponse:
    storage = context(request)
    row = require_owner(storage, request, dataset_id)
    user = current_user(request)
    if body.new_owner_display_name is not None and (user is None or not user.is_admin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="only an admin can transfer dataset ownership",
        )
    # GOV-10: draft -> published KHÔNG được đi qua PATCH trực tiếp — phải qua
    # publish_requests (POST .../publish-requests rồi admin approve). Các
    # chuyển trạng thái khác (published -> deprecated/disabled, lùi về draft)
    # không bị chặn, chỉ riêng việc publish mới cần phê duyệt.
    if body.status == "published" and row["status"] != "published":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "publishing a dataset requires an approved publish request — "
                "see POST /v1/datasets/{dataset_id}/publish-requests"
            ),
        )
    try:
        storage.database.update_dataset(dataset_id, body)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return describe_dataset(storage, dataset_id)


def _delete_labelstudio_projects(storage: StorageContext, dataset_id: UUID) -> None:
    failures: list[str] = []
    config = labelstudio_config(storage.settings)
    for row in storage.database.list_labelstudio_projects(dataset_id, None):
        project_id = int(row["project_id"])
        try:
            delete_labelstudio_project(config, project_id)
        except LabelStudioClientError as error:
            failures.append(f"project_id={project_id}: {error}")
            logger.warning(
                "không xoá được project Label Studio khi xoá dataset",
                extra={
                    "dataset_id": str(dataset_id),
                    "labelstudio_project_id": project_id,
                    "error": str(error),
                },
            )
    if failures:
        raise LabelStudioClientError(
            "could not delete every Label Studio project for dataset: "
            f"dataset_id={str(dataset_id)!r}, failures={failures!r}"
        )


def _hard_delete_and_gc(
    storage: StorageContext,
    dataset_id: UUID,
    audit_user_id: UUID | None,
    audit_action: str,
    audit_metadata: dict[str, Any],
) -> dict[str, Any]:
    """Delete Label Studio projects, audit, registry state, and orphan blobs.

    The helper is shared by direct deletion and Trash purge so both routes
    enforce the same external-cleanup invariant and ordering.
    """
    # Delete external projects before the local mapping disappears. This is a
    # hard invariant: a successful Dataset Hub deletion must not leave mapped
    # Label Studio projects behind. If Label Studio is unavailable, keep the
    # dataset so the same request can be retried safely.
    try:
        _delete_labelstudio_projects(storage, dataset_id)
    except LabelStudioClientError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "dataset was not deleted because its Label Studio projects could not "
                f"be removed: {error}"
            ),
        ) from error

    # Audit only after the external cleanup succeeds. It still precedes the
    # registry deletion because audit_log.dataset_id uses ON DELETE SET NULL.
    storage.database.record_audit(
        audit_user_id, audit_action, dataset_id, audit_metadata
    )
    try:
        removed_hashes = storage.database.delete_dataset(dataset_id)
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
    # Xoá NGAY blob mồ côi do CHÍNH lần xoá này gây ra — CHỈ trong phạm vi
    # removed_hashes (content_sha256 vừa mất alias), KHÔNG quét toàn bảng
    # `blobs` như scripts/collect_garbage.py. Quét toàn kho ở đây từng gây sự
    # cố thật: một lần xoá dataset nhỏ vô tình dọn luôn hàng chục nghìn blob
    # rác tồn đọng từ trước, khiến request treo hàng chục phút vì xoá S3 tuần
    # tự. collect_orphan_blobs_among() tự kiểm lại điều kiện mồ côi trong
    # transaction (db/garbage.py::delete_unreferenced_blobs) nên không xoá
    # nhầm nội dung mà dataset KHÁC vừa mới alias tới, và tự cắt ở
    # MAX_SYNC_DELETE nếu dataset quá lớn — phần dư để GC định kỳ dọn nốt.
    return collect_orphan_blobs_among(storage.database, storage.s3, storage.iceberg, removed_hashes)


@router.delete("/v1/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(dataset_id: UUID, request: Request) -> None:
    # Delete mapped Label Studio projects and this dataset's registry state.
    # Shared blobs remain intact while another dataset still references them;
    # see _hard_delete_and_gc()/collect_orphan_blobs_among().
    #
    # Xoá dataset đòi CHẶT HƠN editor — require_owner() mặc định đã cho editor
    # đi qua (đúng cho mọi route sửa state khác), nên dùng
    # _require_owner_or_admin() ở đây để loại editor, cùng mẫu với route quản
    # lý dataset_members bên dưới.
    storage = context(request)
    row = _require_owner_or_admin(storage, request, dataset_id)
    user = current_user(request)
    _hard_delete_and_gc(
        storage,
        dataset_id,
        user.user_id if user is not None else None,
        "dataset.deleted",
        {"slug": row["slug"]},
    )


@router.post("/v1/datasets/{dataset_id}/trash", response_model=DatasetResponse)
def trash_dataset(dataset_id: UUID, request: Request) -> DatasetResponse:
    """Soft delete: ẩn khỏi /v1/datasets/search mặc định, còn khôi phục được
    trong 7 ngày (Trash). Cùng bậc quyền với hard-delete (owner/admin, không
    editor) — trash vẫn là hành động phá huỷ tiềm năng (dataset biến mất khỏi
    mọi danh sách bình thường), không phải một PATCH state vô hại."""
    storage = context(request)
    row = _require_owner_or_admin(storage, request, dataset_id)
    if row["deleted_at"] is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="dataset is already in trash"
        )
    user = current_user(request)
    try:
        trashed = storage.database.trash_dataset(dataset_id)
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    storage.database.record_audit(
        user.user_id if user is not None else None,
        "dataset.trashed",
        dataset_id,
        {"slug": row["slug"], "delete_at": trashed["delete_at"].isoformat()},
    )
    return describe_dataset(storage, dataset_id)


@router.post("/v1/datasets/{dataset_id}/restore", response_model=DatasetResponse)
def restore_dataset(dataset_id: UUID, request: Request) -> DatasetResponse:
    """Đưa dataset ra khỏi Trash — cùng bậc quyền owner/admin như trash/purge."""
    storage = context(request)
    row = _require_owner_or_admin(storage, request, dataset_id)
    if row["deleted_at"] is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="dataset is not in trash")
    user = current_user(request)
    try:
        storage.database.restore_dataset(dataset_id)
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    storage.database.record_audit(
        user.user_id if user is not None else None,
        "dataset.restored",
        dataset_id,
        {"slug": row["slug"]},
    )
    return describe_dataset(storage, dataset_id)


@router.post("/v1/datasets/{dataset_id}/purge", response_model=PurgeResult)
def purge_dataset(dataset_id: UUID, request: Request) -> PurgeResult:
    """Permanently delete an eligible dataset from Trash.

    This uses the same Label Studio cleanup, registry deletion, and scoped
    blob garbage collection as direct deletion, but records dataset.purged.
    The server enforces delete_at because clients can bypass or disagree with
    the UI clock.
    """
    storage = context(request)
    row = _require_owner_or_admin(storage, request, dataset_id)
    if row["deleted_at"] is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="dataset is not in trash — purge requires trashing it first",
        )
    if row["delete_at"] is not None and row["delete_at"] > datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"grace period has not elapsed yet: eligible at {row['delete_at'].isoformat()}",
        )
    user = current_user(request)
    result = _hard_delete_and_gc(
        storage,
        dataset_id,
        user.user_id if user is not None else None,
        "dataset.purged",
        {"slug": row["slug"]},
    )
    return PurgeResult(**result)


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
    require_owner(storage, request, dataset_id, min_role="viewer")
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
    require_owner(storage, request, dataset_id, min_role="viewer")
    rows, total = storage.database.dataset_activity(dataset_id, limit, offset)
    return ActivitySearchResponse(items=rows, total=total)


# ── Chia sẻ dataset — chỉ owner/admin quản lý, editor KHÔNG được (dù editor
# được require_owner cho qua ở mọi route khác) ─────────────────────────────────
@router.get("/v1/datasets/{dataset_id}/members", response_model=list[DatasetMemberResponse])
def list_members(dataset_id: UUID, request: Request) -> list[DatasetMemberResponse]:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return [
        DatasetMemberResponse(**row) for row in storage.database.list_dataset_members(dataset_id)
    ]


@router.put("/v1/datasets/{dataset_id}/members", response_model=DatasetMemberResponse)
def upsert_member(
    dataset_id: UUID, body: DatasetMemberUpsertRequest, request: Request
) -> DatasetMemberResponse:
    storage = context(request)
    row = _require_owner_or_admin(storage, request, dataset_id)
    user = current_user(request)
    assert user is not None  # _require_owner_or_admin đã loại user is None (service key)
    try:
        target_user_id = storage.database.resolve_user_id(body.display_name)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if target_user_id == row["owner_id"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="the dataset owner already has full access, cannot also be a member",
        )
    storage.database.upsert_dataset_member(dataset_id, target_user_id, body.role, user.user_id)
    storage.database.record_audit(
        user.user_id,
        "member.upserted",
        dataset_id,
        {"target": body.display_name, "role": body.role},
    )
    members = storage.database.list_dataset_members(dataset_id)
    added = next(m for m in members if m["user_id"] == target_user_id)
    return DatasetMemberResponse(**added)


@router.delete("/v1/datasets/{dataset_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(dataset_id: UUID, user_id: UUID, request: Request) -> None:
    storage = context(request)
    _require_owner_or_admin(storage, request, dataset_id)
    user = current_user(request)
    try:
        storage.database.remove_dataset_member(dataset_id, user_id)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    storage.database.record_audit(
        user.user_id if user is not None else None,
        "member.removed",
        dataset_id,
        {"target_user_id": str(user_id)},
    )


@router.get("/v1/datasets/{dataset_id}/audit-log", response_model=AuditLogResponse)
def get_dataset_audit_log(
    dataset_id: UUID,
    request: Request,
    limit: int = 50,
    offset: int = 0,
) -> AuditLogResponse:
    """SEC-09/AUD-02, phạm vi tối thiểu — chỉ owner/admin xem được (không phải
    viewer/editor), vì log này lộ ai có quyền gì trên dataset."""
    storage = context(request)
    _require_owner_or_admin(storage, request, dataset_id)
    rows, total = storage.database.dataset_audit_log(dataset_id, limit, offset)
    return AuditLogResponse(items=rows, total=total)


# ── Quy trình phê duyệt publish (GOV-10) — owner/editor gửi yêu cầu, CHỈ admin
# duyệt. approve là con đường DUY NHẤT đưa dataset sang published (PATCH bị
# chặn ở update_dataset() phía trên) ─────────────────────────────────────────
@router.post(
    "/v1/datasets/{dataset_id}/publish-requests",
    response_model=PublishRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
def request_publish(dataset_id: UUID, request: Request) -> PublishRequestResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id)  # editor trở lên được gửi yêu cầu
    user = current_user(request)
    assert user is not None  # require_owner() mặc định loại service key
    try:
        request_id = storage.database.create_publish_request(dataset_id, user.user_id)
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    storage.database.record_audit(user.user_id, "publish_request.created", dataset_id, {})
    rows = storage.database.list_publish_requests(dataset_id)
    created = next(r for r in rows if r["request_id"] == request_id)
    return PublishRequestResponse(**created)


@router.get(
    "/v1/datasets/{dataset_id}/publish-requests",
    response_model=list[PublishRequestResponse],
)
def list_publish_requests(dataset_id: UUID, request: Request) -> list[PublishRequestResponse]:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return [
        PublishRequestResponse(**row)
        for row in storage.database.list_publish_requests(dataset_id)
    ]


@router.post(
    "/v1/datasets/{dataset_id}/publish-requests/{request_id}/approve",
    response_model=PublishRequestResponse,
)
def approve_publish_request(
    dataset_id: UUID, request_id: UUID, body: PublishReviewRequest, request: Request
) -> PublishRequestResponse:
    storage = context(request)
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="only an admin can approve a publish request",
        )
    try:
        row = storage.database.review_publish_request(
            dataset_id, request_id, user.user_id, approve=True, note=body.note
        )
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    storage.database.record_audit(
        user.user_id, "publish_request.approved", dataset_id, {"request_id": str(request_id)}
    )
    return PublishRequestResponse(**row)


@router.post(
    "/v1/datasets/{dataset_id}/publish-requests/{request_id}/reject",
    response_model=PublishRequestResponse,
)
def reject_publish_request(
    dataset_id: UUID, request_id: UUID, body: PublishReviewRequest, request: Request
) -> PublishRequestResponse:
    storage = context(request)
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="only an admin can reject a publish request",
        )
    try:
        row = storage.database.review_publish_request(
            dataset_id, request_id, user.user_id, approve=False, note=body.note
        )
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    storage.database.record_audit(
        user.user_id, "publish_request.rejected", dataset_id, {"request_id": str(request_id)}
    )
    return PublishRequestResponse(**row)
