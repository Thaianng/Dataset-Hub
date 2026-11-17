from collections.abc import Iterable
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from storage_api.native_database import NativeDatabaseRoute
from pydantic import JsonValue

from storage_api.annotation import commit_annotation, validate_against_dataset
from storage_api.annotation_normalize import normalized_identifier
from storage_api.annotation_preview import parse_annotation_preview
from storage_api.database import AnnotationSetRow
from storage_api.deps import (
    StorageContext,
    actor_name,
    context,
    current_user,
    require_owner,
    stamp_creator,
)
from storage_api.errors import (
    AnnotationPreviewError,
    AnnotationValidationError,
    ConflictError,
    CursorValidationError,
    NotFoundError,
    ObjectIntegrityError,
    ObjectMissingError,
    ObjectTooLargeError,
)
from storage_api.models import (
    AnnotationCommitRequest,
    AnnotationMatchReport,
    AnnotationRow,
    AnnotationRowsRequest,
    AnnotationRowsResponse,
    AnnotationReviewRequest,
    AnnotationSetResponse,
    AnnotationSetSearchRequest,
    AnnotationSetSearchResponse,
    AnnotationValidateRequest,
)

router = APIRouter(route_class=NativeDatabaseRoute)


def describe_annotation_set(
    storage: StorageContext,
    row: AnnotationSetRow,
    replayed: bool,
) -> AnnotationSetResponse:
    return AnnotationSetResponse(
        **row.__dict__,
        url=storage.s3.presign_get(row.s3_bucket, row.s3_key),
        replayed=replayed,
    )


@router.post("/v1/annotations/validate", response_model=AnnotationMatchReport)
def validate_annotation(
    body: AnnotationValidateRequest,
    request: Request,
) -> AnnotationMatchReport:
    """Kiểm file nhãn có khớp bộ dữ liệu không, TRƯỚC khi commit. Không ghi gì.

    `assets` trong commit là do client khai; endpoint này mở file ra đối chiếu
    với ảnh thật trong bộ, nên bắt được trường hợp nộp nhầm nhãn của bộ khác.
    """
    storage = context(request)
    require_owner(storage, request, body.dataset_id)
    try:
        report = validate_against_dataset(
            storage.s3, storage.database, body, storage.settings.max_annotation_bytes
        )
    except AnnotationValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except ObjectTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(error)
        ) from error
    except (NotFoundError, ObjectMissingError) as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return AnnotationMatchReport(
        supported=report.supported,
        reason=report.reason,
        fits=report.fits,
        referenced_count=report.referenced_count,
        matched_count=report.matched_count,
        unmatched_count=report.unmatched_count,
        unmatched_references=report.unmatched_references,
        ambiguous_count=report.ambiguous_count,
        ambiguous_references=report.ambiguous_references,
        matched_hashes=report.matched_hashes,
        dataset_asset_count=report.dataset_asset_count,
        coverage_pct=report.coverage_pct,
        record_count=report.record_count,
    )


@router.post(
    "/v1/annotations/commit",
    response_model=AnnotationSetResponse,
    status_code=status.HTTP_201_CREATED,
)
def commit_annotation_set(
    body: AnnotationCommitRequest,
    request: Request,
) -> AnnotationSetResponse:
    storage = context(request)
    require_owner(storage, request, body.dataset_id)
    body = stamp_creator(request, body)
    try:
        result = commit_annotation(
            storage.s3,
            storage.database,
            body,
            storage.settings.max_annotation_bytes,
            "accepted",
        )
    except AnnotationValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except ObjectTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(error),
        ) from error
    except (NotFoundError, ObjectMissingError) as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return describe_annotation_set(storage, result.annotation_set, result.replayed)


@router.get(
    "/v1/annotation-sets/{annotation_set_id}",
    response_model=AnnotationSetResponse,
)
def get_annotation_set(annotation_set_id: UUID, request: Request) -> AnnotationSetResponse:
    storage = context(request)
    row = storage.database.annotation_set(annotation_set_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"annotation set does not exist: annotation_set_id={str(annotation_set_id)!r}",
        )
    require_owner(storage, request, row.dataset_id, min_role="viewer")
    canonical = storage.database.annotation_set_metadata(normalized_identifier(annotation_set_id))
    return describe_annotation_set(storage, row, False).model_copy(update={
        "canonical_annotation_set_id": None if canonical is None else canonical.annotation_set_id,
    })


@router.patch(
    "/v1/annotation-sets/{annotation_set_id}/review",
    response_model=AnnotationSetResponse,
)
def review_annotation_set(
    annotation_set_id: UUID,
    body: AnnotationReviewRequest,
    request: Request,
) -> AnnotationSetResponse:
    storage = context(request)
    row = storage.database.annotation_set_metadata(annotation_set_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"annotation set does not exist: annotation_set_id={str(annotation_set_id)!r}",
        )
    require_owner(storage, request, row.dataset_id)
    reviewer = current_user(request)
    if row.source_system == "cvat":
        raise HTTPException(status_code=409, detail="Review CVAT annotations in their job using Acceptance / Completed; Hub synchronizes that decision automatically")
    reviewed = storage.database.review_annotation_set(
        annotation_set_id, body.decision, actor_name(request)
    )
    if reviewed is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"annotation set disappeared during review: annotation_set_id={str(annotation_set_id)!r}",
        )
    storage.database.record_audit(
        None if reviewer is None else reviewer.user_id,
        "annotation.reviewed",
        row.dataset_id,
        {"annotation_set_id": str(annotation_set_id), "decision": body.decision},
    )
    return describe_annotation_set(storage, reviewed, False)


@router.post("/v1/annotation-sets/search", response_model=AnnotationSetSearchResponse)
def search_annotation_sets(
    body: AnnotationSetSearchRequest,
    request: Request,
) -> AnnotationSetSearchResponse:
    storage = context(request)
    # AnnotationSetSearchRequest.dataset_id là bắt buộc — luôn đúng 1 dataset.
    require_owner(storage, request, body.dataset_id, min_role="viewer")
    try:
        page = storage.database.search_annotation_sets(body)
    except CursorValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    return AnnotationSetSearchResponse(
        items=[describe_annotation_set(storage, row, False) for row in page.items],
        next_cursor=page.next_cursor,
    )


def build_annotation_rows_response(
    storage: StorageContext,
    dataset_id: UUID | None,
    task: str,
    annotation_format: str,
    annotation_sets: Iterable[AnnotationSetRow],
    annotation_set_count: int,
    limit: int,
    source_truncated: bool,
    allowed_references: set[str] | None,
    total_rows_hint: int | None,
) -> AnnotationRowsResponse:
    preview_rows: list[tuple[UUID, str, str | None, JsonValue]] = []
    seen_references: set[str] = set()
    total_rows = 0
    processed_sets = 0
    try:
        for annotation_set in annotation_sets:
            processed_sets += 1
            remaining = max(limit + 1 - len(preview_rows), 0)
            content = storage.s3.read_annotation_preview(
                annotation_set.s3_bucket,
                annotation_set.s3_key,
                storage.settings.max_annotation_bytes,
                "MAX_ANNOTATION_BYTES",
                annotation_set.content_sha256,
                annotation_set.size_bytes,
            )
            preview = parse_annotation_preview(
                content,
                annotation_set.annotation_format,
                annotation_set.original_name,
                remaining,
                allowed_references,
            )
            total_rows += preview.total_rows
            for row in preview.rows:
                if row.asset_reference is not None and row.asset_reference in seen_references:
                    continue
                if row.asset_reference is not None:
                    seen_references.add(row.asset_reference)
                preview_rows.append(
                    (
                        annotation_set.annotation_set_id,
                        annotation_set.original_name,
                        row.asset_reference,
                        row.label,
                    )
                )
                if len(preview_rows) > limit:
                    break
            if total_rows_hint is not None and len(preview_rows) > limit:
                break
    except AnnotationPreviewError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except ObjectMissingError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ObjectTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(error),
        ) from error
    except ObjectIntegrityError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    references = {
        asset_reference
        for _, _, asset_reference, _ in preview_rows
        if asset_reference is not None
    }
    resolved: dict[str, str] = {}
    if dataset_id is not None:
        resolved, _, _ = storage.database.resolve_asset_references(dataset_id, references)
    rows: list[AnnotationRow] = []
    seen_assets: set[str] = set()
    for annotation_set_id, original_name, asset_reference, label in preview_rows:
        content_sha256 = resolved.get(asset_reference) if asset_reference is not None else None
        identity = content_sha256 or asset_reference
        if identity is not None and identity in seen_assets:
            continue
        if identity is not None:
            seen_assets.add(identity)
        rows.append(
            AnnotationRow(
                annotation_set_id=annotation_set_id,
                original_name=original_name,
                asset_reference=asset_reference,
                content_sha256=content_sha256,
                label=label,
            )
        )
        if len(rows) == limit:
            break
    truncated = (
        source_truncated
        or processed_sets < annotation_set_count
        or len(preview_rows) > limit
        or total_rows > limit
    )
    return AnnotationRowsResponse(
        task=task,
        annotation_format=annotation_format,
        annotation_set_count=annotation_set_count,
        total_rows=total_rows_hint if total_rows_hint is not None else total_rows,
        rows=rows,
        truncated=truncated,
    )


@router.post("/v1/annotation-rows/search", response_model=AnnotationRowsResponse)
def search_annotation_rows(body: AnnotationRowsRequest, request: Request) -> AnnotationRowsResponse:
    storage = context(request)
    require_owner(storage, request, body.dataset_id, min_role="viewer")
    page = storage.database.search_annotation_sets(
        AnnotationSetSearchRequest(
            dataset_id=body.dataset_id,
            task=body.task,
            annotation_format=body.annotation_format,
            active_only=True,
            limit=min(body.limit + 1, 500),
        )
    )
    return build_annotation_rows_response(
        storage,
        body.dataset_id,
        body.task,
        body.annotation_format,
        page.items,
        len(page.items),
        body.limit,
        page.next_cursor is not None,
        None,
        storage.database.active_annotation_asset_count(
            body.dataset_id, body.task, body.annotation_format
        ),
    )
