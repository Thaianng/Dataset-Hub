"""Upload one annotation artifact while preserving its original bytes."""

import hashlib
import logging
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import UUID

from pydantic import JsonValue

from storage_client.api import StorageApiConnector, parse_landing_targets, validate_json_object
from storage_client.checkpoint import FileRecord
from storage_client.uploader import upload_file_with_retry

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AnnotationUploadResult:
    annotation_set_id: UUID
    content_sha256: str
    annotation_format: str
    media_type: str
    asset_reference_count: int
    assets: list[str]
    s3_bucket: str
    s3_key: str
    size_bytes: int
    url: str
    replayed: bool


def required_string(response: dict[str, object], field: str) -> str:
    value = response.get(field)
    if not isinstance(value, str):
        raise RuntimeError(
            f"annotation response field must be a string: field={field!r}, value={value!r}"
        )
    return value


def parse_annotation_result(response: dict[str, object]) -> AnnotationUploadResult:
    raw_assets = response.get("assets")
    if not isinstance(raw_assets, list) or not all(
        isinstance(value, str) for value in raw_assets
    ):
        raise RuntimeError(f"annotation response assets are invalid: value={raw_assets!r}")
    asset_reference_count = response.get("asset_reference_count")
    size_bytes = response.get("size_bytes")
    replayed = response.get("replayed")
    if not isinstance(asset_reference_count, int):
        raise RuntimeError(
            "annotation response asset_reference_count must be an integer: "
            f"value={asset_reference_count!r}"
        )
    if not isinstance(size_bytes, int):
        raise RuntimeError(
            f"annotation response size_bytes must be an integer: value={size_bytes!r}"
        )
    if not isinstance(replayed, bool):
        raise RuntimeError(
            f"annotation response replayed must be a boolean: value={replayed!r}"
        )
    return AnnotationUploadResult(
        annotation_set_id=UUID(required_string(response, "annotation_set_id")),
        content_sha256=required_string(response, "content_sha256"),
        annotation_format=required_string(response, "annotation_format"),
        media_type=required_string(response, "media_type"),
        asset_reference_count=asset_reference_count,
        assets=[str(value) for value in raw_assets],
        s3_bucket=required_string(response, "s3_bucket"),
        s3_key=required_string(response, "s3_key"),
        size_bytes=size_bytes,
        url=required_string(response, "url"),
        replayed=replayed,
    )


def file_sha256(path: Path, chunk_size_bytes: int) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(chunk_size_bytes):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_existing_annotation_matches(
    response: dict[str, object],
    source: Path,
    dataset_id: UUID,
    task: str,
    annotation_format: str,
    media_type: str,
    source_system: str,
    created_by: str,
    assets: list[str],
    metadata: dict[str, JsonValue],
    supersedes: UUID | None,
    chunk_size_bytes: int,
) -> None:
    expected = {
        "dataset_id": str(dataset_id),
        "task": task,
        "annotation_format": annotation_format,
        "media_type": media_type,
        "source_system": source_system,
        "original_name": source.name,
        "original_path": str(source.resolve()),
        "metadata": metadata,
    }
    # Creator and inferred supersedes belong to the server; empty assets request server resolution.
    if supersedes is not None:
        expected["supersedes"] = str(supersedes)
    mismatches = {
        field: {"expected": value, "actual": response.get(field)}
        for field, value in expected.items()
        if response.get(field) != value
    }
    if assets and set(assets) != set(parse_annotation_result(response).assets):
        mismatches["assets"] = {"expected": sorted(set(assets)), "actual": response.get("assets")}
    expected_hash = str(metadata["cli_source_sha256"]) if "cli_source_sha256" in metadata else required_string(response, "content_sha256")
    actual_hash = file_sha256(source, chunk_size_bytes)
    if actual_hash != expected_hash:
        mismatches["content_sha256"] = {
            "expected": expected_hash,
            "actual": actual_hash,
        }
    if mismatches:
        raise RuntimeError(
            "annotation_set_id already exists with different file or metadata: "
            f"annotation_set_id={response.get('annotation_set_id')!r}, "
            f"mismatches={mismatches!r}"
        )


def validate_landed_annotation(
    api: StorageApiConnector,
    dataset_id: UUID,
    task: str,
    annotation_format: str,
    landing_key: str,
    original_name: str,
) -> dict[str, object]:
    """Đối chiếu file nhãn ĐÃ landing với ảnh thật trong bộ, trước khi commit.

    Cùng bước preflight mà UI wizard chạy (POST /v1/annotations/validate) —
    không nhân bản logic đối chiếu ở client, chỉ gọi cùng một endpoint để CLI và
    UI luôn thấy chung một kết quả.
    """
    return api.post(
        "/v1/annotations/validate",
        {
            "dataset_id": str(dataset_id),
            "task": task,
            "annotation_format": annotation_format,
            "landing_key": landing_key,
            "original_name": original_name,
        },
    )


def upload_annotation(
    source: Path,
    annotation_set_id: UUID,
    dataset_id: UUID,
    task: str,
    annotation_format: str,
    media_type: str,
    source_system: str,
    created_by: str,
    assets: list[str],
    metadata: dict[str, JsonValue],
    supersedes: UUID | None,
    api_url: str,
    api_key: str,
    max_attempts: int,
    chunk_size_bytes: int,
    strict_match: bool = True,
) -> AnnotationUploadResult:
    if not source.is_file():
        raise FileNotFoundError(f"annotation file does not exist: path={str(source)!r}")
    if max_attempts < 1:
        raise ValueError(f"max attempts must be positive: value={max_attempts}")
    if chunk_size_bytes < 65536:
        raise ValueError(f"chunk size must be at least 65536 bytes: value={chunk_size_bytes}")
    invalid_assets = [
        value
        for value in assets
        if len(value) != 64 or any(character not in "0123456789abcdef" for character in value)
    ]
    if invalid_assets:
        raise ValueError(
            "assets must contain lowercase SHA-256 hashes: "
            f"invalid_examples={invalid_assets[:20]!r}"
        )

    stat = source.stat()
    record = FileRecord(
        source_root=str(source.parent.resolve()),
        relative_path=source.name,
        absolute_path=source.resolve(),
        size_bytes=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
    )
    api = StorageApiConnector(api_url, max_attempts, api_key)
    api.require_dataset(dataset_id)
    existing = api.get_optional(f"/v1/annotation-sets/{str(annotation_set_id)}")
    if existing is not None:
        ensure_existing_annotation_matches(
            existing,
            source,
            dataset_id,
            task,
            annotation_format,
            media_type,
            source_system,
            created_by,
            assets,
            metadata,
            supersedes,
            chunk_size_bytes,
        )
        canonical_id = existing.get("canonical_annotation_set_id")
        result = existing if canonical_id is None else api.get_required(f"/v1/annotation-sets/{canonical_id}")
        return replace(parse_annotation_result(result), replayed=True)
    presign = api.post(
        "/v1/annotations/presign",
        {
            "dataset_id": str(dataset_id),
            "source_system": source_system,
            "items": [{"original_name": source.name}],
        },
    )
    targets = parse_landing_targets(presign)
    if len(targets) != 1:
        raise RuntimeError(
            f"annotation presign returned the wrong item count: returned={len(targets)}"
        )
    target = targets[0]
    upload_file_with_retry(target, record, chunk_size_bytes, max_attempts)

    report = validate_landed_annotation(
        api, dataset_id, task, annotation_format, target.landing_key, source.name
    )
    supported = bool(report.get("supported"))
    fits = bool(report.get("fits"))
    if supported:
        # Cùng quy tắc UI wizard: khi đối chiếu được, `assets` thật sự gửi lên
        # commit là những gì file nhãn CHỨNG MINH nó tham chiếu tới (matched
        # hash từ validate), không phải danh sách do manifest khai tay — hai
        # đường lệch nhau khi manifest liệt kê thừa/thiếu so với nội dung file.
        raw_matched = report.get("matched_hashes")
        if isinstance(raw_matched, list) and all(isinstance(v, str) for v in raw_matched):
            assets = list(raw_matched)
    if supported and not fits:
        unmatched = report.get("unmatched_references")
        examples = unmatched[:5] if isinstance(unmatched, list) else []
        message = (
            f"annotation does not fit dataset: path={str(source)!r}, "
            f"dataset_id={str(dataset_id)!r}, "
            f"referenced={report.get('referenced_count')}, "
            f"matched={report.get('matched_count')}, "
            f"unmatched={report.get('unmatched_count')}, examples={examples!r}. "
            "File nhãn này có phải của bộ khác không?"
        )
        if strict_match:
            raise RuntimeError(message)
        logger.warning(message)
    elif not supported:
        logger.info(
            "annotation match check skipped: path=%r, reason=%r",
            str(source),
            report.get("reason"),
        )

    response = api.post(
        "/v1/annotations/commit",
        {
            "annotation_set_id": str(annotation_set_id),
            "dataset_id": str(dataset_id),
            "task": task,
            "annotation_format": annotation_format,
            "media_type": media_type,
            "source_system": source_system,
            "original_name": source.name,
            "original_path": str(source.resolve()),
            "landing_key": target.landing_key,
            "created_by": created_by,
            "assets": assets,
            "metadata": metadata,
            "supersedes": None if supersedes is None else str(supersedes),
        },
    )
    return parse_annotation_result(validate_json_object(response, "annotation commit"))
