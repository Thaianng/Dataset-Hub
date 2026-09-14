from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, status

from storage_api import prelabel_client
from storage_api.deps import (
    StorageContext,
    context,
    current_user,
    require_owner,
    stamp_creator,
)
from storage_api.models import (
    FreezeVersionRequest,
    PrelabelReleaseRequest,
    PrelabelRunCreateRequest,
    PrelabelRunResponse,
    SearchRequest,
    SplitRatio,
    VersionResponse,
    VersionSelector,
)
from storage_api.errors import ConflictError
from storage_api.versioning import describe_version, freeze_version_from_annotation_set

router = APIRouter()


def _require_prelabel_run(storage: StorageContext, run_id: UUID) -> dict:
    row = storage.database.prelabel_run(run_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"prelabel run does not exist: run_id={str(run_id)!r}",
        )
    return row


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
    biết toàn bộ luồng: gọi IDP-Prelabel-Pipeline qua HTTP và gộp thành một
    annotation revision live. Dataset version chỉ được tạo bởi checkpoint ở
    tab Phiên bản."""
    storage = context(request)
    require_owner(storage, request, dataset_id)
    body = stamp_creator(request, body)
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
    require_owner(storage, request, dataset_id, min_role="viewer")
    return [PrelabelRunResponse(**row) for row in storage.database.prelabel_runs(dataset_id)]


@router.get("/v1/prelabel/runs/{run_id}", response_model=PrelabelRunResponse)
def get_prelabel_run(run_id: UUID, request: Request) -> PrelabelRunResponse:
    """UI poll endpoint này để lấy n_done/n_total/status."""
    storage = context(request)
    row = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, row["dataset_id"], min_role="viewer")
    return PrelabelRunResponse(**row)


@router.post("/v1/prelabel/runs/{run_id}/cancel", response_model=PrelabelRunResponse)
def cancel_prelabel_run(run_id: UUID, request: Request) -> PrelabelRunResponse:
    """Stop new claims and cancel every provider session already queued or running."""
    storage = context(request)
    row = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, row["dataset_id"])
    user = current_user(request)
    cancelled_by = user.display_name if user is not None else "internal-service"
    try:
        session_ids = storage.database.cancel_prelabel_run(run_id, cancelled_by)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    assert session_ids is not None

    config = storage.database.prelabel_config()
    base_url = str(config["base_url"]) if config is not None else storage.settings.idp_prelabel_url
    timeout = (
        float(config["submit_timeout_seconds"])
        if config is not None
        else storage.settings.prelabel_submit_timeout_seconds
    )
    for session_id in session_ids:
        try:
            prelabel_client.cancel_session(base_url, session_id, timeout)
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=(
                    f"run was marked cancelled but provider session could not be stopped: "
                    f"run_id={run_id!s}, session_id={session_id!r}, error={error}"
                ),
            ) from error

    updated = storage.database.prelabel_run(run_id)
    assert updated is not None
    return PrelabelRunResponse(**updated)


@router.post("/v1/prelabel/runs/{run_id}/pause", response_model=PrelabelRunResponse)
def pause_prelabel_run(run_id: UUID, request: Request) -> PrelabelRunResponse:
    storage = context(request)
    row = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, row["dataset_id"])
    if not storage.database.pause_prelabel_run(run_id):
        current = _require_prelabel_run(storage, run_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "only a pending or running prelabel run can be paused: "
                f"run_id={run_id!s}, status={current['status']!r}"
            ),
        )
    user = current_user(request)
    storage.database.record_audit(
        user.user_id if user is not None else None,
        "prelabel.paused",
        row["dataset_id"],
        {"run_id": str(run_id)},
    )
    return PrelabelRunResponse(**_require_prelabel_run(storage, run_id))


@router.post("/v1/prelabel/runs/{run_id}/resume", response_model=PrelabelRunResponse)
def resume_prelabel_run(run_id: UUID, request: Request) -> PrelabelRunResponse:
    storage = context(request)
    row = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, row["dataset_id"])
    if not storage.database.resume_prelabel_run(run_id):
        current = _require_prelabel_run(storage, run_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "only a paused prelabel run can be resumed: "
                f"run_id={run_id!s}, status={current['status']!r}"
            ),
        )
    user = current_user(request)
    storage.database.record_audit(
        user.user_id if user is not None else None,
        "prelabel.resumed",
        row["dataset_id"],
        {"run_id": str(run_id)},
    )
    return PrelabelRunResponse(**_require_prelabel_run(storage, run_id))


@router.post(
    "/v1/prelabel/runs/{run_id}/release",
    response_model=VersionResponse,
    status_code=status.HTTP_201_CREATED,
)
def release_prelabel_run(
    run_id: UUID, body: PrelabelReleaseRequest, request: Request
) -> VersionResponse:
    storage = context(request)
    run = _require_prelabel_run(storage, run_id)
    require_owner(storage, request, run["dataset_id"])
    body = stamp_creator(request, body)
    if run["status"] != "done" or run["annotation_set_id"] is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "prelabel can only be released after every item is resolved and the annotation set is saved: "
                f"run_id={run_id!s}, status={run['status']!r}"
            ),
        )
    if run["dataset_version"] is not None and run["dataset_version"] != body.dataset_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "prelabel run was already released with another version: "
                f"run_id={run_id!s}, dataset_version={run['dataset_version']!r}"
            ),
        )

    annotation_set = storage.database.annotation_set(run["annotation_set_id"])
    if (
        annotation_set is None
        or annotation_set.dataset_id != run["dataset_id"]
        or annotation_set.source_system != "idp-prelabel"
        or annotation_set.metadata.get("prelabel_run_id") != str(run_id)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "prelabel annotation set does not match its run provenance: "
                f"run_id={run_id!s}, annotation_set_id={run['annotation_set_id']!s}"
            ),
        )

    lock = storage.database.try_acquire_dataset_version_lock(run["dataset_id"])
    if lock is None:
        try:
            lock = storage.database.wait_for_dataset_version_lock(run["dataset_id"], 30)
        except ConflictError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    try:
        existing = storage.database.version_by_dataset(run["dataset_id"], body.dataset_version)
        if existing is not None:
            selector = existing.get("selector") or {}
            if selector.get("prelabel_run_id") != str(run_id):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "dataset version already belongs to another snapshot: "
                        f"dataset_id={run['dataset_id']!s}, dataset_version={body.dataset_version!r}"
                    ),
                )
            if not storage.database.link_prelabel_release(run_id, body.dataset_version):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"prelabel run could not be linked to its released version: run_id={run_id!s}",
                )
            return describe_version(existing)

        dataset = storage.database.dataset(run["dataset_id"])
        if dataset is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"dataset does not exist: dataset_id={run['dataset_id']!s}",
            )
        freeze_request = FreezeVersionRequest(
            dataset_name=str(dataset["slug"]),
            dataset_version=body.dataset_version,
            dataset_id=run["dataset_id"],
            created_by=body.created_by,
            selector=VersionSelector(dataset_id=run["dataset_id"]),
            split=SplitRatio(train=100, val=0, test=0),
        )
        version = freeze_version_from_annotation_set(
            storage.s3,
            storage.database,
            storage.iceberg,
            freeze_request,
            run["annotation_set_id"],
            run_id,
        )
        if not storage.database.link_prelabel_release(run_id, body.dataset_version):
            raise RuntimeError(
                "prelabel version was frozen but could not be linked to its run: "
                f"run_id={run_id!s}, dataset_version={body.dataset_version!r}"
            )
        user = current_user(request)
        storage.database.record_audit(
            user.user_id if user is not None else None,
            "prelabel.released",
            run["dataset_id"],
            {
                "run_id": str(run_id),
                "annotation_set_id": str(run["annotation_set_id"]),
                "dataset_version": body.dataset_version,
            },
        )
        return version
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    finally:
        storage.database.release_dataset_version_lock(lock, run["dataset_id"])
