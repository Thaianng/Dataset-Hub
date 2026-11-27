from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request, status
from storage_api.native_database import NativeDatabaseRoute

from storage_api.annotation_auto import commit_auto_label
from storage_api.deps import context, current_user, require_owner, stamp_creator
from storage_api.errors import (
    AnnotationValidationError,
    ConflictError,
    NotFoundError,
    ObjectMissingError,
)
from storage_api.ingest import maybe_trigger_huggingface_label_source, run_batch
from storage_api.models import (
    AutoLabelCommitRequest,
    AutoLabelCommitResult,
    IngestBatchReport,
    IngestCommitRequest,
    IngestSourceCreateRequest,
    IngestSourceItem,
    IngestSourceItemSelectionRequest,
    IngestSourceItemSelectionResponse,
    IngestSourceItemsResponse,
    IngestSourceResponse,
    ParquetSplitRequest,
    ParquetSplitResponse,
    PdfSplitRequest,
    PdfSplitResponse,
    SourceWorkItem,
)
from storage_api.parquet_split import commit_parquet_source
from storage_api.pdf_split import PdfSplitError, split_pdf_source
from storage_api.sources import (
    DATASET_ARCHIVE_SUFFIXES,
    derive_filename,
    expand_source,
    locator_expiry,
    locator_is_signed,
)

router = APIRouter(route_class=NativeDatabaseRoute)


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
            body,
            storage.settings.ingest_workers,
            storage.settings.max_image_bytes,
            storage.settings.max_audio_bytes,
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
    # created_by của nguồn không chỉ là metadata hiển thị: NiFi đọc lại nó ở
    # pha kéo về và gắn vào MỌI annotation set sinh ra từ nguồn này
    # (scripts/nifi_bootstrap/pull_sources.py -> commit-label/commit-parquet),
    # nên đóng dấu ở đây là đóng dấu cho cả chuỗi phía sau.
    body = stamp_creator(request, body)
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
        source_id, dataset_id, effective_kind, body.uri, body.source_system, body.created_by,
        items,
        {
            index
            for index, (locator, _size) in enumerate(items)
            if derive_filename(locator).lower().endswith(DATASET_ARCHIVE_SUFFIXES)
        },
        body.auto_start,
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


# ── Màn duyệt file: xem nguồn có gì, bỏ bớt, rồi mới cho NiFi chạy ───────────
def _source_of_dataset(storage, dataset_id: UUID, source_id: UUID) -> dict:
    """Dòng nguồn, đã kiểm nó thuộc đúng dataset trong URL.

    Kiểm riêng chứ không tin `source_id` là đủ: require_owner() chỉ uỷ quyền
    trên `dataset_id`, nên một source_id của bộ khác lọt qua đây sẽ là đường
    đọc/sửa nguồn của người khác bằng chính quyền hợp lệ trên bộ của mình.
    """
    row = next(
        (r for r in storage.database.sources(dataset_id) if r["source_id"] == source_id), None
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"source does not exist for this dataset: source_id={source_id!r}",
        )
    return row


def _require_pending(source: dict, action: str) -> None:
    """Chỉ nguồn chưa bắt đầu mới sửa được lựa chọn.

    Sau khi start, item có thể đã nằm trong một flowfile đang bay trên NiFi —
    "bỏ" nó lúc đó là lời hứa không giữ được (byte vẫn về, alias vẫn tạo).
    Dừng hẳn một nguồn đang chạy là việc của /cancel, và nó nói đúng điều nó
    làm: xoá phần chưa giao, phần đang bay thì kệ.
    """
    if source["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"cannot {action}: source is already started (status={source['status']!r}). "
                "Dùng /cancel để dừng một nguồn đang chạy."
            ),
        )


@router.get(
    "/v1/datasets/{dataset_id}/sources/{source_id}/items",
    response_model=IngestSourceItemsResponse,
)
def list_source_items(
    dataset_id: UUID,
    source_id: UUID,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    only: Annotated[
        Literal["all", "selected", "excluded", "quarantined"], Query()
    ] = "all",
) -> IngestSourceItemsResponse:
    """Danh sách file của một nguồn — cái mà màn duyệt hiển thị.

    Không quét lại nguồn ngoài: expand_source() đã liệt kê đồng bộ ngay lúc
    đăng ký và ghi thẳng vào ingest_source_items, nên đây chỉ là đọc DB. Cũng
    dùng được SAU khi nguồn chạy xong, để xem file nào bị quarantine vì lý do
    gì (`only=quarantined`) — trước đây `ingest_source_items` không có route
    đọc nào nên thông tin đó không tới được người dùng.
    """
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    source = _source_of_dataset(storage, dataset_id, source_id)
    page = storage.database.source_items(source_id, limit, offset, only)
    rows = page["items"]
    return IngestSourceItemsResponse(
        source=IngestSourceResponse(**source),
        n_total=page["n_total"],
        n_selected=page["n_selected"],
        n_selected_archives=page["n_selected_archives"],
        n_excluded=page["n_excluded"],
        n_landed=page["n_landed"],
        n_quarantined=page["n_quarantined"],
        selected_bytes=page["selected_bytes"],
        items=[
            IngestSourceItem(
                **row,
                is_signed_url=locator_is_signed(row["locator"]),
                expires_at=locator_expiry(row["locator"]),
            )
            for row in rows
        ],
        # Trang cuối trả None thay vì offset trỏ vào khoảng trống: client cứ
        # đi tiếp khi còn next_offset, không phải tự suy ra từ len(items).
        next_offset=offset + len(rows) if len(rows) == limit else None,
    )


@router.patch(
    "/v1/datasets/{dataset_id}/sources/{source_id}/items",
    response_model=IngestSourceItemSelectionResponse,
)
def update_source_item_selection(
    dataset_id: UUID,
    source_id: UUID,
    body: IngestSourceItemSelectionRequest,
    request: Request,
) -> IngestSourceItemSelectionResponse:
    """Bỏ/chọn lại file trước khi kéo, theo danh sách index hoặc theo glob.

    Không xoá dòng (khác /cancel): người dùng phải đổi ý được, và danh sách
    đầy đủ của nguồn là thứ duy nhất còn lại để đối chiếu — liệt kê lại repo
    lần nữa có thể ra kết quả khác vì repo đã thay đổi.
    """
    storage = context(request)
    require_owner(storage, request, dataset_id)
    source = _source_of_dataset(storage, dataset_id, source_id)
    _require_pending(source, "change file selection")
    n_changed = storage.database.set_source_item_selection(
        source_id, body.excluded, body.item_indexes, body.match_glob
    )
    return IngestSourceItemSelectionResponse(
        source=IngestSourceResponse(**_source_of_dataset(storage, dataset_id, source_id)),
        n_changed=n_changed,
    )


@router.delete(
    "/v1/datasets/{dataset_id}/sources/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def discard_source(dataset_id: UUID, source_id: UUID, request: Request) -> None:
    """Bỏ hẳn một nguồn CHƯA bắt đầu — không để lại dấu vết.

    Khác /cancel (dừng một nguồn ĐANG chạy, giữ lại dòng 'failed' làm dấu
    vết): nguồn 'pending' chưa kéo về byte nào, chưa có alias nào, chưa có
    object nào trên S3 — không có gì để ghi sổ, nên xoá hẳn thay vì để lại
    một dòng 'failed' gây hiểu nhầm là đã có chuyện gì hỏng.

    Có route này vì nếu không, mỗi lần người dùng đổi ý ở màn duyệt (quay
    lại, dán link khác) sẽ để lại một nguồn 'pending' nằm đó vĩnh viễn.
    """
    storage = context(request)
    require_owner(storage, request, dataset_id)
    source = _source_of_dataset(storage, dataset_id, source_id)
    _require_pending(source, "discard this source")
    if not storage.database.discard_source(source_id):
        # _require_pending kiểm rồi mới xoá; giữa hai bước đó một request
        # khác có thể đã cho nguồn chạy. Đọc lại để báo đúng chuyện.
        _require_pending(_source_of_dataset(storage, dataset_id, source_id), "discard this source")


@router.post(
    "/v1/datasets/{dataset_id}/sources/{source_id}/start",
    response_model=IngestSourceResponse,
)
def start_source(dataset_id: UUID, source_id: UUID, request: Request) -> IngestSourceResponse:
    """'pending' -> 'ready'. NiFi nhận việc từ lượt poll kế tiếp (≤30 giây).

    Một chiều: không có đường quay lại 'pending'. Item đã giao cho NiFi thì
    không rút lại được.
    """
    storage = context(request)
    require_owner(storage, request, dataset_id)
    source = _source_of_dataset(storage, dataset_id, source_id)
    _require_pending(source, "start this source")
    if storage.database.start_source(source_id) is None:
        # HAI lý do khác nhau, không gộp làm một. _require_pending() ở trên
        # kiểm rồi mới chạy, nên giữa hai bước đó một request KHÁC có thể đã
        # bấm bắt đầu (hai người, hoặc một người bấm hai lần) — khi đó
        # start_source() trả None vì WHERE status='pending' không khớp nữa,
        # KHÔNG phải vì hết file. Đọc lại dòng nguồn để nói đúng chuyện gì
        # đã xảy ra, thay vì báo "every file is excluded" cho một nguồn đang
        # chạy ngon lành.
        current = _source_of_dataset(storage, dataset_id, source_id)
        _require_pending(current, "start this source")
        selection = storage.database.source_items(source_id, 1, 0, "selected")
        selected_archives = int(selection["n_selected_archives"])
        selected_items = int(selection["n_selected"])
        if selected_archives > 1 or (selected_archives == 1 and selected_items != 1):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "each archive is one dataset: select exactly one archive and no other "
                    "files, or create a separate dataset for each archive"
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="cannot start this source: every file is excluded",
        )
    return IngestSourceResponse(**_source_of_dataset(storage, dataset_id, source_id))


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
    # Giá trị trả về (danh sách dataset vừa có nguồn kết thúc) từng dùng để tự
    # động freeze v1; đường đó đã bỏ, nhưng lượt dọn vẫn phải chạy — đây vẫn là
    # endpoint duy nhất được poll đều đặn.
    storage.database.abandon_exhausted_source_items()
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
        items.append(
            SourceWorkItem(**row, fetch_url=fetch_url, filename=derive_filename(locator))
        )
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
    # Trả về nguồn vừa cập nhật, trước đây dùng để thử auto-freeze v1; đường đó
    # đã bỏ nên chỉ còn cần chính tác dụng phụ ghi sổ.
    updated_source = storage.database.mark_source_item_quarantined(source_id, item_index, reason)
    maybe_trigger_huggingface_label_source(storage.database, updated_source)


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
    result = commit_auto_label(
        storage.s3, storage.database, body, storage.settings.max_annotation_bytes,
        "accepted",
    )
    if result.status == "committed":
        storage.database.mark_source_item_landed(source_id, item_index)
    else:
        storage.database.mark_source_item_quarantined(
            source_id, item_index, result.reason or "auto_label_failed"
        )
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
        return ParquetSplitResponse(
            n_rows=0, n_images_committed=0, n_images_quarantined=0, label_skip_reason=str(error)
        )
    except ObjectMissingError as error:
        storage.database.mark_source_item_quarantined(source_id, item_index, str(error))
        return ParquetSplitResponse(
            n_rows=0, n_images_committed=0, n_images_quarantined=0, label_skip_reason=str(error)
        )
    if result.n_images_committed > 0:
        storage.database.mark_source_item_landed(source_id, item_index)
    else:
        storage.database.mark_source_item_quarantined(
            source_id, item_index, "no images could be extracted from this parquet file"
        )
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
    body = stamp_creator(request, body)
    try:
        result = split_pdf_source(
            storage.s3,
            storage.database,
            body.dataset_id,
            body.source_system,
            body.landing_key,
            body.created_by,
            storage.settings.ingest_workers,
            storage.settings.max_image_bytes,
            storage.settings.max_pdf_bytes,
            body.original_name,
            dpi=body.dpi,
        )
    except (PdfSplitError, ObjectMissingError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    return PdfSplitResponse(
        n_pages=result.n_pages,
        n_images_committed=result.n_images_committed,
        n_images_quarantined=result.n_images_quarantined,
        content_sha256s=result.content_sha256s,
    )
