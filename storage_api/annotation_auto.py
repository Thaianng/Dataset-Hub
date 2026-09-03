"""Commit nhãn tự động cho nguồn xa (huggingface-labels) — không biết trước
task/annotation_format, server tự đoán từ tên file rồi validate+commit trong
một lần gọi. Khác annotation.py (commit_annotation): ở đó client (browser
upload) LUÔN khai task/format tường minh qua UI.

Vì sao không tái dùng commit_annotation() thẳng: nó coi task/format sai là
lỗi client (422/AnnotationValidationError) — đúng cho người dùng chọn nhầm,
sai cho pipeline tự động nơi "không đoán được format" là kết quả bình
thường (nhiều file trong repo không phải nhãn), cần quarantine êm chứ
không phải raise.
"""

import logging
from uuid import uuid4

from storage_api.annotation import commit_annotation, validate_against_dataset
from storage_api.database import DatabaseConnector
from storage_api.errors import AnnotationValidationError, ConflictError, NotFoundError
from storage_api.models import (
    AnnotationCommitRequest,
    AnnotationValidateRequest,
    AutoLabelCommitRequest,
    AutoLabelCommitResult,
)
from storage_api.s3 import S3Connector
from storage_api.sources import ANNOTATION_FORMAT_TO_TASK, detect_annotation_format

logger = logging.getLogger(__name__)

# Khớp annotation_formats.media_type trong schema.sql — cần truyền tường
# minh vì AnnotationCommitRequest yêu cầu, không tự tra bảng ở đây (tránh
# thêm một round-trip DB chỉ để lấy hằng số tĩnh).
ANNOTATION_FORMAT_MEDIA_TYPE = {
    "coco": "application/json",
    "yolo": "text/plain",
    "voc-xml": "application/xml",
    "jsonl": "application/x-ndjson",
    "csv": "text/csv",
    "parquet": "application/vnd.apache.parquet",
}


def commit_auto_label(
    s3: S3Connector,
    database: DatabaseConnector,
    request: AutoLabelCommitRequest,
    max_bytes: int,
    review_status: str,
) -> AutoLabelCommitResult:
    annotation_format = detect_annotation_format(request.original_name)
    if annotation_format is None:
        return AutoLabelCommitResult(
            status="quarantined",
            reason=f"could not detect annotation format from filename: {request.original_name!r}",
        )
    task = ANNOTATION_FORMAT_TO_TASK.get(annotation_format)
    if task is None:
        # Không thể xảy ra nếu ANNOTATION_FORMAT_TO_TASK phủ đủ mọi giá trị
        # LABEL_SUFFIX_TO_FORMAT/COCO_NAME_HINTS có thể trả về — giữ nhánh
        # này để lỗi rõ ràng thay vì KeyError nếu hai bảng lệch nhau sau này.
        return AutoLabelCommitResult(
            status="quarantined",
            reason=f"no task mapping for detected format: {annotation_format!r}",
        )
    media_type = ANNOTATION_FORMAT_MEDIA_TYPE.get(annotation_format, "application/octet-stream")

    validate_request = AnnotationValidateRequest(
        dataset_id=request.dataset_id,
        task=task,
        annotation_format=annotation_format,
        landing_key=request.landing_key,
        original_name=request.original_name,
    )
    try:
        report = validate_against_dataset(s3, database, validate_request, max_bytes)
    except (AnnotationValidationError, NotFoundError) as error:
        return AutoLabelCommitResult(
            status="quarantined",
            task=task,
            annotation_format=annotation_format,
            reason=str(error),
        )
    if not report.supported:
        return AutoLabelCommitResult(
            status="quarantined", task=task, annotation_format=annotation_format, reason=report.reason
        )
    if report.ambiguous_count > 0:
        return AutoLabelCommitResult(
            status="quarantined",
            task=task,
            annotation_format=annotation_format,
            reason=f"{report.ambiguous_count} references match multiple images ambiguously",
        )
    if not report.fits:
        return AutoLabelCommitResult(
            status="quarantined",
            task=task,
            annotation_format=annotation_format,
            reason=(
                f"{report.unmatched_count}/{report.referenced_count} references "
                "do not match any image in this dataset"
            ),
        )

    commit_request = AnnotationCommitRequest(
        annotation_set_id=uuid4(),
        dataset_id=request.dataset_id,
        task=task,
        annotation_format=annotation_format,
        media_type=media_type,
        source_system=request.source_system,
        original_name=request.original_name,
        landing_key=request.landing_key,
        created_by=request.created_by,
        assets=report.matched_hashes,
        metadata={"auto_detected": True},
    )
    try:
        result = commit_annotation(
            s3, database, commit_request, max_bytes, review_status
        )
    except (AnnotationValidationError, ConflictError, NotFoundError) as error:
        return AutoLabelCommitResult(
            status="quarantined", task=task, annotation_format=annotation_format, reason=str(error)
        )
    return AutoLabelCommitResult(
        status="committed",
        task=task,
        annotation_format=annotation_format,
        annotation_set_id=result.annotation_set.annotation_set_id,
    )
