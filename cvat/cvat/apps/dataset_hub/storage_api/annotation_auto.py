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

import json
import logging
from datetime import UTC, datetime
from pathlib import PurePosixPath
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from storage_api.annotation import commit_annotation, validate_against_dataset
from storage_api.database import DatabaseConnector
from storage_api.errors import AnnotationValidationError, ConflictError, NotFoundError
from storage_api.models import (
    AnnotationCommitRequest,
    AnnotationValidateRequest,
    AutoLabelCommitRequest,
    AutoLabelCommitResult,
)
from storage_api.s3 import S3Connector, landing_key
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


class QAJsonlRecord(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    image: str = Field(min_length=1)
    problem: str = Field(min_length=1)
    answer: str = Field(min_length=1)


def qa_jsonl_to_coco(content: bytes) -> bytes:
    """Preserve answers while mapping image questions to editable CVAT tags."""
    images: list[dict[str, int | str]] = []
    annotations: list[dict[str, int | str | dict[str, str]]] = []
    image_ids: dict[str, int] = {}
    original_paths: dict[str, str] = {}
    for line_number, raw in enumerate(content.splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            record = QAJsonlRecord.model_validate_json(raw)
        except ValidationError as error:
            raise AnnotationValidationError(
                f"QA JSONL line {line_number} has invalid image/problem/answer: {error}"
            ) from error
        name = PurePosixPath(record.image.replace("\\", "/")).name
        if not name or name in {".", ".."}:
            raise AnnotationValidationError(f"QA JSONL line {line_number} has invalid image path: {record.image!r}")
        previous_path = original_paths.get(name)
        if previous_path is not None and previous_path != record.image:
            raise AnnotationValidationError(
                f"QA JSONL has different images with the same basename: "
                f"first={previous_path!r}, second={record.image!r}"
            )
        original_paths[name] = record.image
        image_id = image_ids.get(name)
        if image_id is None:
            image_id = len(images) + 1
            image_ids[name] = image_id
            images.append({"id": image_id, "file_name": name})
        question = record.problem.removeprefix("<image>").strip()
        if not question:
            raise AnnotationValidationError(f"QA JSONL line {line_number} has an empty question")
        annotations.append({
            "id": len(annotations) + 1,
            "image_id": image_id,
            "category_id": 1,
            "text": record.answer,
            "document_annotation": {"kind": "qa", "key": question},
        })
    if not annotations:
        raise AnnotationValidationError("QA JSONL contains no question/answer records")
    return json.dumps(
        {"images": images, "categories": [{"id": 1, "name": "QA"}], "annotations": annotations},
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")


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

    original_name = request.original_name
    landing = request.landing_key
    metadata: dict[str, bool | str] = {"auto_detected": True}
    if annotation_format == "jsonl":
        content = s3.read_annotation_landing(landing, max_bytes)
        first_line = next((line for line in content.splitlines() if line.strip()), None)
        if first_line is not None:
            try:
                first_record = json.loads(first_line)
            except json.JSONDecodeError:
                first_record = None
            if isinstance(first_record, dict) and {"image", "problem", "answer"} <= first_record.keys():
                try:
                    converted = qa_jsonl_to_coco(content)
                except AnnotationValidationError as error:
                    return AutoLabelCommitResult(status="quarantined", task="visual-question-answering", annotation_format="coco", reason=str(error))
                original_name = f"{request.original_name.rsplit('.', 1)[0]}.coco.json"
                landing = landing_key(s3.raw_root, request.source_system, original_name, datetime.now(UTC), str(uuid4()))
                s3.put_landing(landing, converted, "application/json")
                task = "visual-question-answering"
                annotation_format = "coco"
                media_type = "application/json"
                metadata["converted_from"] = request.original_name

    validate_request = AnnotationValidateRequest(
        dataset_id=request.dataset_id,
        task=task,
        annotation_format=annotation_format,
        landing_key=landing,
        original_name=original_name,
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
        original_name=original_name,
        landing_key=landing,
        created_by=request.created_by,
        assets=report.matched_hashes,
        metadata=metadata,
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
