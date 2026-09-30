"""Upload images first, then original-format annotation artifacts from a manifest."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Mapping
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from storage_client.annotation_uploader import AnnotationUploadResult, upload_annotation
from storage_client.api import StorageApiConnector
from storage_client.uploader import CheckpointHashes, UploadSummary, upload_directory, walk_images


class AnnotationManifestItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    annotation_set_id: UUID
    path: Annotated[str, Field(min_length=1, max_length=2048)]
    task: Annotated[str, Field(min_length=1, max_length=128)]
    annotation_format: Annotated[str, Field(min_length=1, max_length=128)]
    media_type: Annotated[str, Field(min_length=1, max_length=255)]
    assets: Annotated[list[str], Field(max_length=10000)]
    metadata: dict[str, JsonValue]
    supersedes: UUID | None


class UploadManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    annotations: Annotated[list[AnnotationManifestItem], Field(min_length=1)]


@dataclass(frozen=True)
class DatasetUploadResult:
    images: UploadSummary
    annotations: list[AnnotationUploadResult]


def load_upload_manifest(path: Path) -> UploadManifest:
    try:
        decoded: object = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise FileNotFoundError(f"upload manifest does not exist: path={str(path)!r}") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(
            f"upload manifest must be UTF-8 JSON: path={str(path)!r}, reason={str(error)!r}"
        ) from error
    try:
        return UploadManifest.model_validate(decoded)
    except ValidationError as error:
        raise ValueError(
            f"upload manifest is invalid: path={str(path)!r}, errors={error.errors()!r}"
        ) from error


def resolve_annotation_path(labels_root: Path, relative_path: str) -> Path:
    root = labels_root.resolve()
    resolved = (root / relative_path).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(
            "annotation path must stay under labels root: "
            f"labels_root={str(root)!r}, path={relative_path!r}"
        )
    return resolved


def resolve_asset_hashes(
    asset_paths: list[str],
    content_hashes: Mapping[str, str],
    annotation_path: str,
) -> list[str]:
    if isinstance(content_hashes, CheckpointHashes):
        try:
            return content_hashes.hashes_for(asset_paths)
        except ValueError as error:
            raise ValueError(f"annotation_path={annotation_path!r}; {error}") from error
    missing = [path for path in asset_paths if path not in content_hashes]
    if missing:
        raise ValueError(
            "annotation manifest references images that were not committed: "
            f"annotation_path={annotation_path!r}, missing={missing[:20]!r}"
        )
    return [content_hashes[path] for path in asset_paths]


def validate_upload_inputs(images_root: Path, labels_root: Path, manifest_path: Path) -> UploadManifest:
    """Validate local inputs before registration, presigning, or uploading any bytes."""
    if not images_root.is_dir() or not labels_root.is_dir():
        raise ValueError(f"Image and label directories are required: images={images_root}, labels={labels_root}")
    manifest = load_upload_manifest(manifest_path)
    images = {record.relative_path for record in walk_images(images_root)}
    if not images:
        raise ValueError(f"No supported images found: {images_root}")
    identifiers = [item.annotation_set_id for item in manifest.annotations]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError(f"Duplicate annotation IDs in manifest: {manifest_path}")
    for item in manifest.annotations:
        label = resolve_annotation_path(labels_root, item.path)
        if not label.is_file() or label.stat().st_size == 0:
            raise ValueError(f"Annotation file is missing or empty: {label}")
        missing = set(item.assets) - images
        if missing:
            raise ValueError(f"Annotation references missing local images: label={label}, examples={sorted(missing)[:20]}")
    return manifest


def upload_dataset(
    images_root: Path,
    labels_root: Path,
    manifest_path: Path,
    dataset_id: UUID,
    source_system: str,
    created_by: str,
    checkpoint_path: Path,
    api_url: str,
    api_key: str,
    batch_size: int,
    concurrency: int,
    max_attempts: int,
    chunk_size_bytes: int,
    strict_match: bool = True,
) -> DatasetUploadResult:
    manifest = validate_upload_inputs(images_root, labels_root, manifest_path)
    # Bắt buộc dataset đã đăng ký TRƯỚC khi tốn công upload — nếu không, ảnh và
    # nhãn vẫn commit được (image_aliases/annotation_sets không có FK tới
    # datasets) nhưng /v1/datasets/search sẽ không bao giờ thấy chúng, vì đó là
    # JOIN với bảng datasets. Đăng ký bằng
    # `python -m dataset_hub_tools.register_dataset` (idempotent) trước khi chạy lệnh này.
    StorageApiConnector(api_url, max_attempts, api_key).require_dataset(dataset_id)
    image_result = upload_directory(
        custom_sources={},
        source=images_root,
        dataset_id=dataset_id,
        source_system=source_system,
        checkpoint_path=checkpoint_path,
        api_url=api_url,
        api_key=api_key,
        batch_size=batch_size,
        concurrency=concurrency,
        max_attempts=max_attempts,
        chunk_size_bytes=chunk_size_bytes,
    )
    if image_result.failed_files:
        raise RuntimeError(
            "image ingest failed; annotation upload was not started: "
            f"failed_count={len(image_result.failed_files)}, "
            f"examples={list(image_result.failed_files.items())[:20]!r}"
        )

    annotation_results = [
        upload_annotation(
            source=resolve_annotation_path(labels_root, item.path),
            annotation_set_id=item.annotation_set_id,
            dataset_id=dataset_id,
            task=item.task,
            annotation_format=item.annotation_format,
            media_type=item.media_type,
            source_system=source_system,
            created_by=created_by,
            assets=resolve_asset_hashes(
                item.assets,
                image_result.content_hashes,
                item.path,
            ),
            metadata=item.metadata,
            supersedes=item.supersedes,
            api_url=api_url,
            api_key=api_key,
            max_attempts=max_attempts,
            chunk_size_bytes=chunk_size_bytes,
            strict_match=strict_match,
        )
        for item in manifest.annotations
    ]
    return DatasetUploadResult(images=image_result, annotations=annotation_results)
