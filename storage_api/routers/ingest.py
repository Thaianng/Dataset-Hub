from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request, status

from storage_api.annotation_auto import commit_auto_label
from storage_api.deps import context, current_user, require_owner
from storage_api.errors import (
    AnnotationValidationError,
    ConflictError,
    NotFoundError,
    ObjectMissingError,
)
from storage_api.ingest import maybe_auto_freeze, run_batch
from storage_api.models import (
    AutoLabelCommitRequest,
    AutoLabelCommitResult,
    IngestBatchReport,
    IngestCommitRequest,
    IngestSourceCreateRequest,
    IngestSourceResponse,
    ParquetSplitRequest,
    ParquetSplitResponse,
    PdfSplitRequest,
    PdfSplitResponse,
    SourceWorkItem,
)
from storage_api.parquet_split import commit_parquet_source
from storage_api.pdf_split import PdfSplitError, split_pdf_source
from storage_api.sources import expand_source

router = APIRouter()


# ── T2 + T3 ────────────────────────────────────────────────────────────────────
@router.post("/v1/ingest/commit", response_model=IngestBatchReport)
def commit_ingested_batch(body: IngestCommitRequest, request: Request) -> IngestBatchReport:
    """Hash, probe, khử trùng, copy sang CAS, ghi bảng. Idempotent theo batch_id.

    2 caller hợp lệ (xem app.py::DUAL_AUTH_PATH_PREFIXES): NiFi qua
    X-Service-Key (current_user(request) is None — service tin cậy tuyệt
    đối, KHÔNG qua require_owner, giữ nguyên hành vi cũ) hoặc UI upload trực
    tiếp qua X-API-Key của user thật (NewDatasetPage.tsx) — trường hợp này
    PHẢI qua require_owner để một user không ghi được vào dataset người khác,
    vì middleware chỉ xác thực (request này là ai), không tự uỷ quyền."""
    storage = context(request)
    if current_user(request) is not None:
        require_owner(storage, request, body.dataset_id)
    try:
        return run_batch(
            storage.s3,
            storage.database,
            storage.iceberg,
            body,
            storage.settings.ingest_workers,
            storage.settings.max_image_bytes,
        )
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error


# ── Nguồn ingest xa: NiFi kéo, byte không đi qua API ───────────────────────────
@router.post(
    "/v1/datasets/{dataset_id}/sources",
    response_model=IngestSourceResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_source(
    dataset_id: UUID,
    body: IngestSourceCreateRequest,
    request: Request,
) -> IngestSourceResponse:
    """Đăng ký nguồn để NiFi kéo về (S3 prefix hoặc URL).

    Khác `/v1/uploads/direct` ở chỗ byte KHÔNG đi qua tiến trình này — API chỉ
    liệt kê nguồn thành từng item, NiFi tải. Dùng cho dữ liệu đã nằm ở S3/URL;
    file trên máy người dùng thì NiFi không với tới nên vẫn phải upload.
    """
    storage = context(request)
    require_owner(storage, request, dataset_id)
    try:
        items = expand_source(storage.s3, body.kind, body.uri)
    except AnnotationValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except Exception as error:  # noqa: BLE001 — lỗi nguồn là dữ liệu, không phải crash
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"could not list source: uri={body.uri!r}, {type(error).__name__}: {error}",
        ) from error
    # Repo HF không có ảnh rời -> expand_source() tự thử liệt kê .parquet
    # thay thế (xem sources.py::expand_source). Item trả về khi đó là các
    # file .parquet, phải lưu kind thật là "huggingface-parquet" để NiFi
    # route đúng qua bootstrap_nifi.py, không phải "huggingface" gốc.
    effective_kind = body.kind
    if body.kind == "huggingface" and items and items[0][0].lower().endswith(".parquet"):
        effective_kind = "huggingface-parquet"
    source_id = uuid4()
    storage.database.create_source(
        source_id, dataset_id, effective_kind, body.uri, body.source_system, body.created_by, items
    )
    return next(
        IngestSourceResponse(**row)
        for row in storage.database.sources(dataset_id)
        if row["source_id"] == source_id
    )


@router.get("/v1/datasets/{dataset_id}/sources", response_model=list[IngestSourceResponse])
def list_sources(dataset_id: UUID, request: Request) -> list[IngestSourceResponse]:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return [IngestSourceResponse(**row) for row in storage.database.sources(dataset_id)]


@router.post(
    "/v1/datasets/{dataset_id}/sources/{source_id}/cancel",
    response_model=IngestSourceResponse,
)
def cancel_source(dataset_id: UUID, source_id: UUID, request: Request) -> IngestSourceResponse:
    """Dừng một nguồn đang kéo dở (vd đăng ký nhầm nguồn quá nặng) — xoá mọi
    item CHƯA resolved nên NiFi hết việc để claim từ lần poll tiếp theo (tối
    đa ~30s). Không dừng được flowfile NiFi đang bay dở ngay lúc gọi, xem
    db/ingest_sources.py::cancel_source. Dùng trước khi xoá dataset để tránh
    race giữa DELETE dataset và ingest vẫn đang chèn image_aliases mới."""
    storage = context(request)
    require_owner(storage, request, dataset_id)
    row = storage.database.cancel_source(source_id)
    if row is None or row["dataset_id"] != dataset_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"source does not exist for this dataset: source_id={source_id!r}",
        )
    return next(r for r in storage.database.sources(dataset_id) if r["source_id"] == source_id)


@router.post("/v1/ingest/sources/claim", response_model=list[SourceWorkItem])
def claim_source_work(
    request: Request,
    limit: Annotated[int | None, Query(ge=1, le=1000)] = None,
) -> list[SourceWorkItem]:
    """NiFi poll endpoint này để lấy việc. Mỗi item chỉ giao cho một bên nhờ
    `FOR UPDATE SKIP LOCKED`, nên chạy nhiều node NiFi không kéo trùng.

    Dọn item hết lượt giao TRƯỚC khi giao việc mới: đây là endpoint duy nhất
    được poll đều đặn (NiFi gọi mỗi 30 giây), nên cũng là chỗ duy nhất chạy
    được một lượt quét định kỳ mà không phải dựng thêm scheduler. Xem
    db/ingest_sources.py::abandon_exhausted_source_items.
    """
    storage = context(request)
    for dataset_id in storage.database.abandon_exhausted_source_items():
        maybe_auto_freeze(storage.s3, storage.database, storage.iceberg, dataset_id)
    rows = storage.database.claim_source_items(limit or 200)
    items: list[SourceWorkItem] = []
    for row in rows:
        locator = str(row["locator"])
        bucket = row["bucket"]
        fetch_url = (
            storage.s3.presign_get(str(bucket), locator)
            if row["kind"] == "s3" and bucket
            else locator
        )
        items.append(SourceWorkItem(**row, fetch_url=fetch_url))
    return items


@router.post("/v1/ingest/sources/{source_id}/items/{item_index}/quarantined", status_code=204)
def mark_source_item_quarantined(
    source_id: UUID, item_index: int, reason: str, request: Request
) -> None:
    # Query param, không phải request body: NiFi gọi endpoint này ngay trên
    # flowfile còn nguyên byte ảnh gốc (chưa qua ReplaceText nào) — đụng vào
    # request body nghĩa là đụng vào content, sẽ phá byte trước khi nó kịp
    # ghi vào quarantine/ trên raw bucket.
    storage = context(request)
    updated_source = storage.database.mark_source_item_quarantined(source_id, item_index, reason)
    if updated_source is not None:
        maybe_auto_freeze(storage.s3, storage.database, storage.iceberg, updated_source["dataset_id"])


@router.post(
    "/v1/ingest/sources/{source_id}/items/{item_index}/commit-label",
    response_model=AutoLabelCommitResult,
)
def commit_auto_label_item(
    source_id: UUID, item_index: int, body: AutoLabelCommitRequest, request: Request
) -> AutoLabelCommitResult:
    """PHA 2 của nguồn Hugging Face: file nhãn đã land, server tự đoán
    task/annotation_format từ original_name rồi validate+commit trong một
    lần gọi (xem storage_api/annotation_auto.py). NiFi không cần biết gì
    về COCO/YOLO/... — nó chỉ gọi endpoint này và đọc `status` trong response
    để quyết định báo landed hay quarantined cho ingest_sources.

    204 không dùng ở đây (khác /landed, /quarantined): client (NiFi) cần
    đọc `status` để biết gọi tiếp mark_source_item_landed hay
    mark_source_item_quarantined — nội dung nhãn đã được xử lý xong bên
    trong endpoint này, việc còn lại chỉ là cập nhật sổ sách ingest_sources.
    """
    storage = context(request)
    result = commit_auto_label(storage.s3, storage.database, body, storage.settings.max_annotation_bytes)
    if result.status == "committed":
        storage.database.mark_source_item_landed(source_id, item_index)
    else:
        storage.database.mark_source_item_quarantined(
            source_id, item_index, result.reason or "auto_label_failed"
        )
    maybe_auto_freeze(storage.s3, storage.database, storage.iceberg, body.dataset_id)
    return result


@router.post(
    "/v1/ingest/sources/{source_id}/items/{item_index}/commit-parquet",
    response_model=ParquetSplitResponse,
)
def commit_parquet_item(
    source_id: UUID, item_index: int, body: ParquetSplitRequest, request: Request
) -> ParquetSplitResponse:
    """Nguồn kind="huggingface-parquet": file .parquet đã land nguyên vẹn
    (NiFi không biết gì về nội dung). Server tự mở bằng pyarrow, tách từng
    row thành ảnh (ghi qua run_batch() y hệt luồng ảnh rời) + nhãn COCO gộp
    (một annotation_set cho cả file), xem storage_api/parquet_split.py.

    Một file .parquet coi là "landed" nếu tách được ÍT NHẤT một ảnh — vẫn có
    thể có ảnh quarantine lẻ tẻ bên trong mà không hỏng cả nguồn, giống ý
    nghĩa 'n_fetched' của luồng ảnh rời (report_source_outcomes trong
    ingest.py).
    """
    storage = context(request)
    try:
        result = commit_parquet_source(
            storage.s3,
            storage.database,
            storage.iceberg,
            body.dataset_id,
            body.source_system,
            body.landing_key,
            body.created_by,
            storage.settings.ingest_workers,
            storage.settings.max_image_bytes,
            storage.settings.max_annotation_bytes,
            source_id,
            item_index,
            body.original_name,
        )
    except AnnotationValidationError as error:
        storage.database.mark_source_item_quarantined(source_id, item_index, str(error))
        maybe_auto_freeze(storage.s3, storage.database, storage.iceberg, body.dataset_id)
        return ParquetSplitResponse(
            n_rows=0, n_images_committed=0, n_images_quarantined=0, label_skip_reason=str(error)
        )
    except ObjectMissingError as error:
        storage.database.mark_source_item_quarantined(source_id, item_index, str(error))
        maybe_auto_freeze(storage.s3, storage.database, storage.iceberg, body.dataset_id)
        return ParquetSplitResponse(
            n_rows=0, n_images_committed=0, n_images_quarantined=0, label_skip_reason=str(error)
        )
    if result.n_images_committed > 0:
        storage.database.mark_source_item_landed(source_id, item_index)
    else:
        storage.database.mark_source_item_quarantined(
            source_id, item_index, "no images could be extracted from this parquet file"
        )
    maybe_auto_freeze(storage.s3, storage.database, storage.iceberg, body.dataset_id)
    return ParquetSplitResponse(
        n_rows=result.n_rows,
        n_images_committed=result.n_images_committed,
        n_images_quarantined=result.n_images_quarantined,
        annotation_set_id=result.annotation_set_id,
        label_skip_reason=result.label_skip_reason,
    )


# ── PDF: land nguyên file qua /v1/uploads/direct rồi gọi endpoint này ─────────
@router.post("/v1/ingest/pdf-split", response_model=PdfSplitResponse)
def split_pdf(body: PdfSplitRequest, request: Request) -> PdfSplitResponse:
    """File .pdf đã land (qua /v1/uploads/direct hoặc CLI presign, KHÔNG
    tách trang tại đó — PDF không có khái niệm "ảnh" tới khi được render,
    khác .zip đã có sẵn byte ảnh trong entry). Server tự mở, render từng
    trang thành PNG, commit qua run_batch() y hệt luồng ảnh rời — CAS dedup
    theo byte áp dụng tự nhiên. Xem storage_api/pdf_split.py.

    Gọi trực tiếp bởi UI/CLI (X-API-Key của user, không phải claim item kiểu
    NiFi) nên cần require_owner ở đây — khác commit_parquet_item vốn chỉ
    NiFi gọi qua X-Service-Key.
    """
    storage = context(request)
    require_owner(storage, request, body.dataset_id)
    try:
        result = split_pdf_source(
            storage.s3,
            storage.database,
            storage.iceberg,
            body.dataset_id,
            body.source_system,
            body.landing_key,
            body.created_by,
            storage.settings.ingest_workers,
            storage.settings.max_image_bytes,
            storage.settings.max_pdf_bytes,
            body.original_name,
        )
    except (PdfSplitError, ObjectMissingError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    maybe_auto_freeze(storage.s3, storage.database, storage.iceberg, body.dataset_id)
    return PdfSplitResponse(
        n_pages=result.n_pages,
        n_images_committed=result.n_images_committed,
        n_images_quarantined=result.n_images_quarantined,
    )
