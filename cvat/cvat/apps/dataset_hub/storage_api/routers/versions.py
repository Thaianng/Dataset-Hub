import json
from datetime import datetime
from typing import Literal, cast
from uuid import UUID

import pyarrow as pa
from fastapi import APIRouter, HTTPException, Request, Response, status
from storage_api.native_database import NativeDatabaseRoute
from pydantic import JsonValue

from storage_api.database import AnnotationSetRow
from storage_api.deps import StorageContext, context, current_user, require_owner, stamp_creator
from storage_api.cvat_sync import checkpoint_cvat
from storage_api.cvat_client import CVATError
from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.errors import ConflictError
from storage_api.iceberg import MAX_MEMBERS_IN_MEMORY
from storage_api.models import (
    AnnotationRowsResponse,
    FreezeVersionRequest,
    VersionAnnotationRowsRequest,
    VersionCompareResponse,
    VersionMemberItem,
    VersionMembersResponse,
    VersionResponse,
    VersionReviewRequest,
    VersionReleaseResponse,
    VersionStatsResponse,
)
from storage_api.routers.annotations import build_annotation_rows_response
from storage_api.version_content import (
    annotation_member_count_for_split,
    annotation_set_ids_for_split,
    effective_annotation_set_ids,
    read_manifest,
    version_annotation_stats,
)
from storage_api.versioning import describe_version, freeze_version

router = APIRouter(route_class=NativeDatabaseRoute)


@router.post("/v1/datasets/{dataset_id}/versions/{dataset_version}/review", response_model=VersionResponse)
def review_dataset_version(
    dataset_id: UUID, dataset_version: str, body: VersionReviewRequest, request: Request,
) -> VersionResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(status_code=403, detail="only an admin can approve or reject a dataset version")
    _require_version_by_dataset(storage, dataset_id, dataset_version)
    try:
        storage.database.review_version(dataset_id, dataset_version, user.user_id, user.display_name, body)
    except ConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return describe_version(_require_version_by_dataset(storage, dataset_id, dataset_version))


@router.get("/v1/datasets/{dataset_id}/versions/{dataset_version}/release", response_model=VersionReleaseResponse)
def get_dataset_version_release(dataset_id: UUID, dataset_version: str, request: Request) -> VersionReleaseResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    row = _require_version_by_dataset(storage, dataset_id, dataset_version)
    if row["release_status"] != "approved":
        raise HTTPException(status_code=409, detail="this version is not approved for training; ask an admin to review it in Versions")
    manifest = read_manifest(storage.s3, str(row["manifest_uri"]))
    user = current_user(request)
    storage.database.record_audit(user.user_id if user else None, "version.release_accessed", dataset_id, {
        "dataset_version": dataset_version, "content_digest": row["content_digest"],
    })
    return VersionReleaseResponse.model_validate({"version": describe_version(row), "manifest": manifest})


# ── Version ────────────────────────────────────────────────────────────────────
def require_no_active_engagement(dataset_id: UUID) -> None:
    """A partner engagement publishes its own version once admin accepts every job."""
    from cvat.apps.engine.models import HubDatasetEngagement

    if HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).exists():
        raise ConflictError("This dataset has an active partner engagement. Its version is published automatically after admin accepts every job; close the engagement before creating another version")


@router.post("/v1/versions", response_model=VersionResponse, status_code=status.HTTP_201_CREATED)
def freeze(body: FreezeVersionRequest, request: Request) -> VersionResponse:
    storage = context(request)
    require_owner(storage, request, body.dataset_id)
    body = stamp_creator(request, body)
    # Reject before the lock wait and the CVAT checkpoint, which pulls and stores every changed job.
    try:
        require_no_active_engagement(body.dataset_id)
    except ConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    checkpoint_lock = storage.database.try_acquire_dataset_version_lock(body.dataset_id)
    if checkpoint_lock is None:
        try:
            checkpoint_lock = storage.database.wait_for_dataset_version_lock(body.dataset_id, 30)
        except ConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
    try:
        try:
            active_prelabel_run = storage.database.active_prelabel_run_for_dataset(body.dataset_id)
            if active_prelabel_run is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "cannot create a dataset version while prelabel is running: "
                        f"dataset_id={body.dataset_id}, run_id={active_prelabel_run['run_id']}"
                    ),
                )
            checkpoint_cvat(storage, body.dataset_id, body.created_by)
            from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction
            from cvat.apps.dataset_hub.engagement_release import assert_checkpoint_current
            with capacity_transaction():
                # Repeat under the capacity lock: an engagement may open during the checkpoint.
                require_no_active_engagement(body.dataset_id)
                assert_checkpoint_current(storage, body.dataset_id)
                return freeze_version(storage.s3, storage.database, storage.iceberg, body)
        except (CVATError, CVATAnnotationError) as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)
            ) from error
        except ConflictError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(error)
            ) from error
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
            ) from error
    finally:
        storage.database.release_dataset_version_lock(checkpoint_lock, body.dataset_id)


def _require_version_owner(
    storage: StorageContext, request: Request, version: dict
) -> None:
    dataset_id = version.get("dataset_id")
    if not isinstance(dataset_id, UUID):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "snapshot version has no valid dataset owner: "
                f"dataset_name={version.get('dataset_name')!r}, "
                f"dataset_version={version.get('dataset_version')!r}"
            ),
        )
    require_owner(storage, request, dataset_id, min_role="viewer")


def _require_version(
    storage: StorageContext,
    request: Request,
    dataset_name: str,
    dataset_version: str,
) -> dict:
    row = storage.database.version(dataset_name, dataset_version)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "dataset version does not exist: "
                f"dataset_name={dataset_name!r}, dataset_version={dataset_version!r}"
            ),
        )
    _require_version_owner(storage, request, row)
    return row


def _require_version_by_dataset(
    storage: StorageContext, dataset_id: UUID, dataset_version: str
) -> dict:
    """Tra version theo UUID dataset thay vì theo tên.

    Vì sao cần: `dataset_name` là TEXT tự do và slug hợp lệ được phép chứa dấu
    "/" (`vtsai/road-signs` — xem CHECK của bảng datasets). Một path param
    mang "%2F" bị Starlette giải mã rồi TÁCH thành hai segment, nên
    /v1/versions/{name}/{version}/... không khớp route nào và trả 404 mặc
    định của framework ({"detail":"Not Found"}) — người dùng không biết vì
    sao. Đường theo UUID không có ký tự nào phá path.

    Nó cũng gỡ luôn giả định "slug dataset == dataset_name của version": hai
    trường này độc lập (freeze cho phép đặt dataset_name bất kỳ), nên UI khoá
    theo dataset_id là đúng bản chất hơn.
    """
    row = storage.database.version_by_dataset(dataset_id, dataset_version)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "dataset version does not exist: "
                f"dataset_id={dataset_id}, dataset_version={dataset_version!r}"
            ),
        )
    return row


@router.get("/v1/versions/{dataset_name}", response_model=list[VersionResponse])
def list_versions(dataset_name: str, request: Request) -> list[VersionResponse]:
    storage = context(request)
    rows = storage.database.versions(dataset_name)
    for row in rows:
        _require_version_owner(storage, request, row)
    return [describe_version(row) for row in rows]


# ROUTE CỤ THỂ (compare) PHẢI ĐĂNG KÝ TRƯỚC route generic {dataset_version}:
# FastAPI/Starlette match theo thứ tự đăng ký, "compare" nếu đặt sau sẽ bị
# route "/v1/versions/{dataset_name}/{dataset_version}" nuốt mất (hiểu nhầm
# "compare" là giá trị dataset_version) — đã verify bug này bằng test thật.
def _compare_versions(
    storage: StorageContext, label: str, row_a: dict, row_b: dict, a: str, b: str
) -> VersionCompareResponse:
    dataset_name = label
    table_a = _read_version_table(storage, row_a)
    table_b = _read_version_table(storage, row_b)

    hashes_a = set(table_a.column("content_sha256").to_pylist())
    hashes_b = set(table_b.column("content_sha256").to_pylist())
    added = hashes_b - hashes_a
    removed = hashes_a - hashes_b
    common = hashes_a & hashes_b

    def annotation_ids(table: object) -> set[str]:
        ids: set[str] = set()
        for row_list in table.column("annotation_set_ids").to_pylist():  # type: ignore[attr-defined]
            ids.update(row_list)
        return ids

    ids_a = annotation_ids(table_a)
    ids_b = annotation_ids(table_b)

    return VersionCompareResponse(
        dataset_name=dataset_name,
        version_a=a,
        version_b=b,
        added_count=len(added),
        removed_count=len(removed),
        common_count=len(common),
        added_sample=[value.hex() for value in list(added)[:100]],
        removed_sample=[value.hex() for value in list(removed)[:100]],
        annotation_sets_added=sorted(ids_b - ids_a),
        annotation_sets_removed=sorted(ids_a - ids_b),
        split_counts_a=cast(dict[str, int], row_a["split_counts"]),
        split_counts_b=cast(dict[str, int], row_b["split_counts"]),
    )


@router.get("/v1/versions/{dataset_name}/compare", response_model=VersionCompareResponse)
def compare_versions(
    dataset_name: str, a: str, b: str, request: Request
) -> VersionCompareResponse:
    storage = context(request)
    return _compare_versions(
        storage,
        dataset_name,
        _require_version(storage, request, dataset_name, a),
        _require_version(storage, request, dataset_name, b),
        a,
        b,
    )


@router.get(
    "/v1/datasets/{dataset_id}/versions/compare", response_model=VersionCompareResponse
)
def compare_dataset_versions(
    dataset_id: UUID, a: str, b: str, request: Request
) -> VersionCompareResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    row_a = _require_version_by_dataset(storage, dataset_id, a)
    row_b = _require_version_by_dataset(storage, dataset_id, b)
    return _compare_versions(storage, str(row_a["dataset_name"]), row_a, row_b, a, b)


@router.get("/v1/versions/{dataset_name}/{dataset_version}", response_model=VersionResponse)
def get_version(dataset_name: str, dataset_version: str, request: Request) -> VersionResponse:
    storage = context(request)
    row = _require_version(storage, request, dataset_name, dataset_version)
    return describe_version(row)


@router.get(
    "/v1/datasets/{dataset_id}/versions/{dataset_version}", response_model=VersionResponse
)
def get_dataset_version(
    dataset_id: UUID, dataset_version: str, request: Request
) -> VersionResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return describe_version(_require_version_by_dataset(storage, dataset_id, dataset_version))




def _version_members(
    storage: StorageContext,
    row: dict,
    response: Response,
    cursor: int | None,
    limit: int,
    split: Literal["train", "val", "test"] | None,
) -> VersionMembersResponse:
    """Đọc ĐÚNG snapshot Iceberg đã ghi lúc freeze — không tính lại từ DB
    sống. Xem docstring storage_api/version_content.py để biết vì sao.

    member_count trả về là tổng CỦA CẢ VERSION (đúng split đang lọc), lấy từ
    dữ liệu tính sẵn lúc freeze (`split_counts` hoặc `member_count` trên
    row) — không phải đếm số dòng của trang này."""
    response.headers["Cache-Control"] = "no-store"
    dataset_id = cast(UUID | None, row["dataset_id"])
    snapshot_id = cast(int | None, row["members_snapshot_id"])
    if dataset_id is None or snapshot_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="snapshot version is missing dataset_id or members_snapshot_id",
        )
    state_page = storage.iceberg.read_dataset_state_page(
        str(dataset_id), snapshot_id, cursor, limit, split
    )
    has_more = state_page.num_rows > limit
    rows = state_page.slice(0, limit).to_pylist()
    items = [
        VersionMemberItem(
            content_sha256=bytes(item["content_sha256"]).hex(),
            split=item["split"] or "all",
            annotation_set_ids=list(item["annotation_set_ids"]),
            alias_id=item["alias_id"],
            dataset_id=item["dataset_id"],
            source_system=item["source_system"],
            original_name=item["original_name"],
            original_path=item["original_path"],
            s3_bucket=item["s3_bucket"],
            s3_key=item["s3_key"],
            mime=item["mime"],
            size_bytes=item["size_bytes"],
            width=item["width"],
            height=item["height"],
            phash64=item["phash64"],
            attrs=json.loads(item["attrs_json"]),
            ingested_at=item["ingested_at"],
            url=storage.s3.presign_preview_get(item["s3_bucket"], item["s3_key"]),
            # Snapshot ghi trước khi có audio không có các cột này.
            kind=item.get("kind") or "image",
            duration_ms=item.get("duration_ms"),
            sample_rate=item.get("sample_rate"),
            channels=item.get("channels"),
        )
        for item in rows
    ]
    next_cursor = int(rows[-1]["seq"]) if has_more and rows else None
    member_count = (
        cast(dict[str, int], row["split_counts"]).get(split, 0)
        if split is not None
        else int(row["member_count"])
    )
    return VersionMembersResponse(
        items=items,
        next_cursor=next_cursor,
        member_count=member_count,
    )


def _read_version_table(storage: StorageContext, version: dict) -> pa.Table:
    dataset_id = cast(UUID | None, version["dataset_id"])
    snapshot_id = cast(int | None, version["members_snapshot_id"])
    if dataset_id is None or snapshot_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="snapshot version is missing dataset_id or members_snapshot_id",
        )
    return storage.iceberg.read_dataset_state(
        str(dataset_id), snapshot_id, MAX_MEMBERS_IN_MEMORY
    )


@router.get(
    "/v1/versions/{dataset_name}/{dataset_version}/members",
    response_model=VersionMembersResponse,
)
def get_version_members(
    dataset_name: str,
    dataset_version: str,
    request: Request,
    response: Response,
    cursor: int | None = None,
    limit: int = 60,
    split: Literal["train", "val", "test"] | None = None,
) -> VersionMembersResponse:
    storage = context(request)
    row = _require_version(storage, request, dataset_name, dataset_version)
    return _version_members(storage, row, response, cursor, limit, split)


@router.get(
    "/v1/datasets/{dataset_id}/versions/{dataset_version}/members",
    response_model=VersionMembersResponse,
)
def get_dataset_version_members(
    dataset_id: UUID,
    dataset_version: str,
    request: Request,
    response: Response,
    cursor: int | None = None,
    limit: int = 60,
    split: Literal["train", "val", "test"] | None = None,
) -> VersionMembersResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    row = _require_version_by_dataset(storage, dataset_id, dataset_version)
    return _version_members(storage, row, response, cursor, limit, split)


@router.get(
    "/v1/datasets/{dataset_id}/versions/{dataset_version}/stats",
    response_model=VersionStatsResponse,
)
def get_dataset_version_stats(
    dataset_id: UUID,
    dataset_version: str,
    request: Request,
    response: Response,
) -> VersionStatsResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    version = _require_version_by_dataset(storage, dataset_id, dataset_version)
    table = _read_version_table(storage, version)
    manifest = read_manifest(storage.s3, str(version["manifest_uri"]))
    raw_snapshot = manifest.get("annotation_sets_snapshot")
    if not isinstance(raw_snapshot, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="version manifest has no valid annotation_sets_snapshot object",
        )
    labeled_member_count, annotation_set_count = version_annotation_stats(
        table,
        effective_annotation_set_ids(raw_snapshot),
    )
    member_count = table.num_rows
    response.headers["Cache-Control"] = "no-store"
    return VersionStatsResponse(
        member_count=member_count,
        labeled_member_count=labeled_member_count,
        unlabeled_member_count=member_count - labeled_member_count,
        annotation_set_count=annotation_set_count,
    )


def _version_annotation_rows(
    storage: StorageContext, version: dict, body: VersionAnnotationRowsRequest
) -> AnnotationRowsResponse:
    table = _read_version_table(storage, version)
    member_annotation_ids = annotation_set_ids_for_split(table, body.split)
    manifest = read_manifest(storage.s3, str(version["manifest_uri"]))
    raw_snapshot = manifest.get("annotation_sets_snapshot")
    if not isinstance(raw_snapshot, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="version manifest has no valid annotation_sets_snapshot object",
        )

    effective_ids = effective_annotation_set_ids(raw_snapshot)
    matching_ids: list[UUID] = []
    for raw_id in sorted(member_annotation_ids):
        if raw_id not in effective_ids:
            continue
        entry = raw_snapshot.get(raw_id)
        if not isinstance(entry, dict):
            continue
        if entry.get("task") != body.task or entry.get("annotation_format") != body.annotation_format:
            continue
        try:
            matching_ids.append(UUID(raw_id))
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"version manifest contains an invalid annotation set ID: {raw_id!r}",
            ) from error

    total_rows_hint = annotation_member_count_for_split(
        table,
        body.split,
        {str(annotation_set_id) for annotation_set_id in matching_ids},
    )

    annotation_sets: list[AnnotationSetRow] = []
    for annotation_set_id in matching_ids[: body.limit + 1]:
        entry = raw_snapshot.get(str(annotation_set_id))
        if not isinstance(entry, dict):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"version manifest has no annotation descriptor: annotation_set_id={annotation_set_id}",
            )
        annotation_sets.append(_annotation_set_from_snapshot(annotation_set_id, entry))
    annotation_sets.sort(key=lambda item: item.created_at, reverse=True)

    dataset_id = cast(UUID | None, version["dataset_id"])
    allowed_references: set[str] = set()
    for item in table.select(
        ["content_sha256", "split", "original_name", "original_path"]
    ).to_pylist():
        if body.split is not None and item["split"] != body.split:
            continue
        allowed_references.add(bytes(item["content_sha256"]).hex())
        allowed_references.add(str(item["original_name"]))
        if item["original_path"] is not None:
            allowed_references.add(str(item["original_path"]))

    return build_annotation_rows_response(
        storage,
        dataset_id,
        body.task,
        body.annotation_format,
        annotation_sets,
        len(matching_ids),
        body.limit,
        len(matching_ids) > len(annotation_sets),
        allowed_references if dataset_id is not None else None,
        total_rows_hint,
    )


def _annotation_set_from_snapshot(
    annotation_set_id: UUID, entry: dict[str, object]
) -> AnnotationSetRow:
    required = {
        "dataset_id",
        "content_sha256",
        "task",
        "annotation_format",
        "media_type",
        "source_system",
        "original_name",
        "landing_key",
        "created_by",
        "created_at",
        "asset_reference_count",
        "s3_bucket",
        "s3_key",
        "size_bytes",
    }
    missing = sorted(required - entry.keys())
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "version annotation descriptor is incomplete: "
                f"annotation_set_id={annotation_set_id}, missing={missing}"
            ),
        )
    raw_assets = entry.get("assets", [])
    raw_metadata = entry.get("metadata", {})
    if not isinstance(raw_assets, list) or not isinstance(raw_metadata, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"version annotation descriptor has invalid assets or metadata: annotation_set_id={annotation_set_id}",
        )
    supersedes = entry.get("supersedes")
    return AnnotationSetRow(
        annotation_set_id=annotation_set_id,
        dataset_id=UUID(str(entry["dataset_id"])),
        content_sha256=str(entry["content_sha256"]),
        task=str(entry["task"]),
        annotation_format=str(entry["annotation_format"]),
        media_type=str(entry["media_type"]),
        source_system=str(entry["source_system"]),
        original_name=str(entry["original_name"]),
        original_path=None if entry.get("original_path") is None else str(entry["original_path"]),
        landing_key=str(entry["landing_key"]),
        created_by=str(entry["created_by"]),
        metadata=cast(dict[str, JsonValue], raw_metadata),
        supersedes=None if supersedes is None else UUID(str(supersedes)),
        review_status=str(entry.get("review_status", "accepted")),
        reviewed_by=None if entry.get("reviewed_by") is None else str(entry["reviewed_by"]),
        reviewed_at=(
            None
            if entry.get("reviewed_at") is None
            else datetime.fromisoformat(str(entry["reviewed_at"]))
        ),
        asset_reference_count=int(cast(int, entry["asset_reference_count"])),
        assets=[str(value) for value in raw_assets],
        created_at=datetime.fromisoformat(str(entry["created_at"])),
        s3_bucket=str(entry["s3_bucket"]),
        s3_key=str(entry["s3_key"]),
        size_bytes=int(cast(int, entry["size_bytes"])),
    )


@router.post(
    "/v1/versions/{dataset_name}/{dataset_version}/annotation-rows/search",
    response_model=AnnotationRowsResponse,
)
def search_version_annotation_rows(
    dataset_name: str,
    dataset_version: str,
    body: VersionAnnotationRowsRequest,
    request: Request,
) -> AnnotationRowsResponse:
    storage = context(request)
    version = _require_version(storage, request, dataset_name, dataset_version)
    return _version_annotation_rows(storage, version, body)


@router.post(
    "/v1/datasets/{dataset_id}/versions/{dataset_version}/annotation-rows/search",
    response_model=AnnotationRowsResponse,
)
def search_dataset_version_annotation_rows(
    dataset_id: UUID,
    dataset_version: str,
    body: VersionAnnotationRowsRequest,
    request: Request,
) -> AnnotationRowsResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    version = _require_version_by_dataset(storage, dataset_id, dataset_version)
    return _version_annotation_rows(storage, version, body)


@router.get("/v1/versions/{dataset_name}/{dataset_version}/manifest")
def get_version_manifest(
    dataset_name: str, dataset_version: str, request: Request
) -> dict:
    """manifest.json nguyên văn — snapshot annotation set tại thời điểm
    freeze, selector, split_counts... Dùng cho AnnotationsTab (chế độ version)
    và trang chi tiết version."""
    storage = context(request)
    row = _require_version(storage, request, dataset_name, dataset_version)
    return read_manifest(storage.s3, str(row["manifest_uri"]))


@router.get("/v1/datasets/{dataset_id}/versions/{dataset_version}/manifest")
def get_dataset_version_manifest(
    dataset_id: UUID, dataset_version: str, request: Request
) -> dict:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    row = _require_version_by_dataset(storage, dataset_id, dataset_version)
    return read_manifest(storage.s3, str(row["manifest_uri"]))
