"""Store immutable annotation artifacts without rewriting their format."""

import hashlib
from dataclasses import dataclass
from uuid import UUID

from storage_api.annotation_match import MatchReport, build_report, extract_references
from storage_api.coco_merge import merge_coco
from storage_api.coco_validation import validate_coco
from storage_api.database import AnnotationSetRow, DatabaseConnector
from storage_api.errors import AnnotationValidationError, ConflictError, NotFoundError
from storage_api.models import AnnotationCommitRequest, AnnotationValidateRequest
from storage_api.s3 import S3Connector
from storage_api.task_contracts import TEXT_TASKS, validate_records


@dataclass(frozen=True)
class AnnotationCommitResult:
    annotation_set: AnnotationSetRow
    replayed: bool


def ensure_replay_matches(row: AnnotationSetRow, request: AnnotationCommitRequest) -> None:
    matches = (
        row.dataset_id == request.dataset_id
        and row.task == request.task
        and row.annotation_format == request.annotation_format
        and row.media_type == request.media_type
        and row.source_system == request.source_system
        and row.original_name == request.original_name
        and row.original_path == request.original_path
        and row.landing_key == request.landing_key
        and row.created_by == request.created_by
        and row.assets == request.assets
        and row.metadata == request.metadata
        and row.supersedes == request.supersedes
    )
    if not matches:
        raise ConflictError(
            "annotation_set_id is already committed with different request fields: "
            f"annotation_set_id={str(request.annotation_set_id)!r}"
        )


def validate_asset_references(
    database: DatabaseConnector,
    dataset_id: UUID,
    asset_hex_values: list[str],
) -> list[bytes]:
    assets = [bytes.fromhex(value) for value in asset_hex_values]
    active_assets = database.active_dataset_image_hashes(dataset_id, assets)
    missing_assets = [value.hex() for value in assets if value not in active_assets]
    if missing_assets:
        raise AnnotationValidationError(
            "annotation references images that are not active members of its dataset: "
            f"missing_count={len(missing_assets)}, examples={missing_assets[:20]!r}"
        )
    return assets


def commit_annotation(
    s3: S3Connector,
    database: DatabaseConnector,
    request: AnnotationCommitRequest,
    max_bytes: int,
    review_status: str,
) -> AnnotationCommitResult:
    database.require_dataset(request.dataset_id)
    existing_set = database.annotation_set(request.annotation_set_id)
    if existing_set is not None:
        ensure_replay_matches(existing_set, request)
        existing_metadata = database.annotation_set_metadata(request.annotation_set_id)
        if existing_metadata is None:
            raise RuntimeError(
                "annotation set disappeared immediately after replay validation: "
                f"annotation_set_id={str(request.annotation_set_id)!r}"
            )
        return AnnotationCommitResult(annotation_set=existing_metadata, replayed=True)

    # Kiểm từ vựng trước khi đọc byte: sai task/format thì không tốn một lượt
    # tải file nhãn nào.
    database.assert_task_accepts_format(request.task, request.annotation_format)

    # Trùng original_name (cùng dataset+task) mà client KHÔNG tự khai
    # supersedes -> coi là "thay thế", tự động suy ra supersedes từ set đang
    # active cùng tên, giống cách ảnh trùng tên tự động thay thế alias cũ.
    # Nếu client ĐÃ khai supersedes rõ ràng, tôn trọng nguyên giá trị đó,
    # không ghi đè bằng suy luận. request là Pydantic frozen — dùng
    # model_copy để tạo bản có supersedes suy ra, dùng cho MỌI bước sau đây
    # (merge COCO, validate assets, ghi DB) thay vì `request` gốc.
    if request.supersedes is None:
        inferred = database.active_sibling_annotation_set(
            request.dataset_id, request.task, request.original_name
        )
        if inferred is not None:
            request = request.model_copy(update={"supersedes": inferred})

    content = s3.read_annotation_landing(request.landing_key, max_bytes)
    validate_records(content, request.task, request.annotation_format)
    if request.supersedes is not None and request.annotation_format in {"jsonl", "csv", "parquet"}:
        previous = database.annotation_set(request.supersedes)
        if previous is None:
            raise NotFoundError(f"Superseded annotation set does not exist: annotation_set_id={request.supersedes}")
        missing = set(previous.assets) - set(request.assets)
        if missing:
            raise AnnotationValidationError(f"Replacing this label file would remove labels for {len(missing)} images; upload the complete file or use a different filename for a partial update")
    if request.annotation_format in {"jsonl", "csv", "parquet"}:
        references, reason, supported = extract_references(content, request.annotation_format, request.original_name)
        if references:
            resolved, ambiguous, _total = database.resolve_asset_references(request.dataset_id, references)
            if references - resolved.keys() or ambiguous or set(resolved.values()) != set(request.assets):
                raise AnnotationValidationError("Record image references must resolve uniquely and match submitted assets; validate the file and submit matched_hashes")
        elif not supported and request.task in {"text-recognition", "image-classification"}:
            raise AnnotationValidationError(f"Cannot validate image references: task={request.task}: {reason}")
    if request.annotation_format == "coco":
        references = validate_coco(content)
        resolved, ambiguous, _total = database.resolve_asset_references(request.dataset_id, references)
        missing = references - resolved.keys()
        if missing or ambiguous:
            raise AnnotationValidationError(
                "COCO image references must resolve uniquely within the dataset: "
                f"missing={sorted(missing)[:20]!r}, ambiguous={sorted(ambiguous)[:20]!r}"
            )
        if set(resolved.values()) != set(request.assets):
            raise AnnotationValidationError(
                "COCO images do not match the submitted assets; validate the annotation file "
                "and submit its matched_hashes as assets"
            )

    # Relabel MỘT PHẦN (supersedes + COCO): supersedes vốn thay thế CẢ FILE,
    # nên nếu không gộp, ảnh không có trong file mới sẽ mất nhãn hoàn toàn dù
    # người dùng chỉ định sửa vài ảnh — đã xác nhận bằng test thật. Dựng lại
    # 1 file COCO gộp TRƯỚC khi hash/lưu, để content_sha256 và assets phản
    # ánh đúng nội dung thật đã ghi, không phải file 1 phần client mới nộp.
    # CHỈ áp dụng khi thật sự merge — mọi trường hợp khác (nộp mới, không
    # supersede, hoặc supersede định dạng khác COCO) giữ NGUYÊN hành vi cũ:
    # assets = danh sách client khai, không tự resolve lại.
    merged = False
    complete_cvat_snapshot = request.source_system == "cvat" and request.metadata.get("cvat_staged_snapshot") is True
    if request.supersedes is not None and request.annotation_format == "coco" and not complete_cvat_snapshot:
        previous_set = database.annotation_set_metadata(request.supersedes)
        if previous_set is None:
            raise NotFoundError(
                f"superseded annotation set does not exist: "
                f"annotation_set_id={str(request.supersedes)!r}"
            )
        previous_content = s3.read_object(
            previous_set.s3_bucket, previous_set.s3_key, max_bytes, "MAX_ANNOTATION_BYTES"
        )
        content = merge_coco(previous_content, content, database, request.dataset_id)
        validate_coco(content)
        merged = True

    if merged:
        # assets do CLIENT khai chỉ phủ phần file họ mới nộp, không phủ phần
        # giữ lại từ file cũ — tính lại từ chính nội dung SẼ ĐƯỢC LƯU.
        references, _reason, supported = extract_references(
            content, request.annotation_format, request.original_name
        )
        if not supported:
            raise AnnotationValidationError(
                "merged COCO content could not be re-parsed for asset references — "
                "this indicates a bug in coco_merge, not a client error"
            )
        resolved, ambiguous, _total = database.resolve_asset_references(
            request.dataset_id, references
        )
        if ambiguous:
            raise AnnotationValidationError(
                "merged annotation file references image names that match multiple "
                f"different images in the dataset: {sorted(ambiguous)[:10]!r}"
            )
        asset_hex_values = sorted(set(resolved.values()))
    else:
        asset_hex_values = list(request.assets)

    assets = validate_asset_references(database, request.dataset_id, asset_hex_values)
    content_sha256 = hashlib.sha256(content).digest()
    existing_blob = database.blob(content_sha256)
    if existing_blob is not None and existing_blob.kind != "annotation":
        raise ConflictError(
            "annotation bytes collide with a blob registered under another kind: "
            f"content_sha256={content_sha256.hex()!r}, existing_kind={existing_blob.kind!r}"
        )
    if existing_blob is None:
        if merged:
            # content KHÔNG còn là nguyên byte tại landing_key (đã dựng lại
            # sau merge) — copy_to_cas() copy object phía SERVER từ
            # landing_key, không đụng gì tới biến `content` trong Python, nên
            # sẽ ghi nhầm byte gốc chưa merge nếu dùng nhầm hàm ở đây.
            s3_key = s3.put_to_cas(
                content,
                content_sha256.hex(),
                request.media_type,
                "annotation",
            )
        else:
            s3_key = s3.copy_to_cas(
                request.landing_key,
                content_sha256.hex(),
                request.media_type,
                "annotation",
            )
        s3_bucket = s3.bucket
        size_bytes = len(content)
    else:
        s3_key = existing_blob.s3_key
        s3_bucket = existing_blob.s3_bucket
        size_bytes = existing_blob.size_bytes

    database.commit_annotation_set(
        request,
        content_sha256,
        s3_bucket,
        s3_key,
        size_bytes,
        assets,
        review_status,
    )
    committed = database.annotation_set_metadata(request.annotation_set_id)
    if committed is None:
        raise RuntimeError(
            "annotation set disappeared immediately after commit: "
            f"annotation_set_id={str(request.annotation_set_id)!r}"
        )
    return AnnotationCommitResult(annotation_set=committed, replayed=False)

def validate_against_dataset(
    s3: S3Connector,
    database: DatabaseConnector,
    request: AnnotationValidateRequest,
    max_bytes: int,
) -> MatchReport:
    """Mở file nhãn ra xem nó thực sự nhắc tới ảnh nào, so với ảnh trong bộ.

    Chạy được trước khi commit nên UI cảnh báo được "nhãn này không thuộc bộ
    data" thay vì để người dùng phát hiện sau khi đã ghi.
    """
    database.require_dataset(request.dataset_id)
    database.assert_task_accepts_format(request.task, request.annotation_format)
    content = s3.read_annotation_landing(request.landing_key, max_bytes)
    record_count = validate_records(content, request.task, request.annotation_format)
    if record_count is not None and request.task in TEXT_TASKS:
        return MatchReport(supported=True, reason=f"Validated {record_count} text records; no image references required", record_count=record_count)
    if request.annotation_format == "coco":
        validate_coco(content)
    references, reason, supported = extract_references(
        content, request.annotation_format, request.original_name
    )
    if not supported:
        dataset_total = database.resolve_asset_references(request.dataset_id, set())[2]
        return MatchReport(supported=False, reason=reason, dataset_asset_count=dataset_total)
    resolved, ambiguous, dataset_total = database.resolve_asset_references(
        request.dataset_id, references
    )
    return build_report(references, resolved, ambiguous, dataset_total)
