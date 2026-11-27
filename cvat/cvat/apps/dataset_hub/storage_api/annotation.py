"""Atomically preserve upload sources and publish canonical task annotations."""

import hashlib
from dataclasses import dataclass, replace
from uuid import UUID

from storage_api.annotation_match import MatchReport, build_report, extract_references
from storage_api.annotation_normalize import (
    NORMALIZATION_KEY,
    json_bytes,
    normalize_annotation,
    normalized_identifier,
    read_records,
)
from storage_api.coco_merge import merge_coco
from storage_api.coco_validation import validate_coco
from storage_api.cvat_attributes import ATTRIBUTE_DEFINITIONS_KEY, AttributeValueError, definitions_json, merged_definitions
from storage_api.database import AnnotationSetRow, DatabaseConnector
from storage_api.errors import AnnotationValidationError, ConflictError, NotFoundError
from storage_api.models import AnnotationCommitRequest, AnnotationValidateRequest
from storage_api.normalization_models import AnnotationArtifact, NormalizedAnnotation
from storage_api.s3 import S3Connector
from storage_api.task_contracts import TEXT_TASKS, validate_records
from storage_api.kie_schema import fill_document_schemas
from storage_client.kie_schema import DatasetKieSchemas


@dataclass(frozen=True)
class AnnotationCommitResult:
    annotation_set: AnnotationSetRow
    replayed: bool


def ensure_replay_matches(
    row: AnnotationSetRow, request: AnnotationCommitRequest
) -> None:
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
        and (request.supersedes is None or row.supersedes == request.supersedes)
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


def annotation_artifact(
    s3: S3Connector,
    database: DatabaseConnector,
    request: AnnotationCommitRequest,
    content: bytes,
    assets: list[bytes],
    review_status: str,
) -> AnnotationArtifact:
    digest = hashlib.sha256(content).digest()
    blob = database.blob(digest)
    if blob is not None:
        if blob.kind != "annotation":
            raise ConflictError(
                f"Annotation bytes collide with another blob kind: sha256={digest.hex()}, kind={blob.kind}"
            )
        return AnnotationArtifact(
            request,
            digest,
            blob.s3_bucket,
            blob.s3_key,
            blob.size_bytes,
            assets,
            review_status,
        )
    key = s3.put_to_cas(content, digest.hex(), request.media_type, "annotation")
    return AnnotationArtifact(
        request, digest, s3.bucket, key, len(content), assets, review_status
    )


def resolved_references(
    database: DatabaseConnector, request: AnnotationCommitRequest, content: bytes
) -> dict[str, str]:
    references, reason, supported = extract_references(
        content, request.annotation_format, request.original_name
    )
    if request.task in TEXT_TASKS and not references:
        if request.assets:
            raise AnnotationValidationError(
                f"Text labels cannot declare image assets: task={request.task}"
            )
        return {}
    if not supported:
        raise AnnotationValidationError(
            f"Cannot resolve annotation images: format={request.annotation_format}, reason={reason}"
        )
    # Exact hashes take precedence over filenames and are verified against the dataset below.
    if request.source_system == "idp-prelabel" and references == set(request.assets):
        return {reference: reference for reference in references}
    resolved, ambiguous, _total = database.resolve_asset_references(
        request.dataset_id, references
    )
    missing = references - resolved.keys()
    if missing or ambiguous or set(resolved.values()) != set(request.assets):
        raise AnnotationValidationError(
            f"Image references must resolve uniquely and match submitted assets: missing={sorted(missing)[:20]}, ambiguous={ambiguous[:20]}, submitted_assets={len(request.assets)}, matched_assets={len(set(resolved.values()))}"
        )
    return resolved


AUDIO_TASKS = frozenset({"automatic-speech-recognition"})


def assert_task_matches_media(media_kind: str, task: str) -> None:
    """Dataset audio chỉ nhận nhãn audio và ngược lại: nhãn COCO trên file ghi
    âm (hay transcript trên ảnh) không có nghĩa và làm hỏng bước chuẩn hoá."""
    if media_kind == "audio" and task not in AUDIO_TASKS:
        raise AnnotationValidationError(
            f"Audio datasets accept only speech labels: task={task}, allowed={sorted(AUDIO_TASKS)}"
        )
    if media_kind != "audio" and task in AUDIO_TASKS:
        raise AnnotationValidationError(
            f"Speech labels need an audio dataset: task={task}, dataset media_kind={media_kind}"
        )


def commit_annotation(
    s3: S3Connector,
    database: DatabaseConnector,
    request: AnnotationCommitRequest,
    max_bytes: int,
    review_status: str,
) -> AnnotationCommitResult:
    database.require_dataset(request.dataset_id)
    existing = database.annotation_set(request.annotation_set_id)
    if existing is not None:
        ensure_replay_matches(existing, request)
        canonical = database.annotation_set(
            normalized_identifier(request.annotation_set_id)
        )
        if canonical is None:
            raise ConflictError(
                f"Existing source has not been normalized; normalize Live before replaying: annotation_set_id={request.annotation_set_id}"
            )
        return AnnotationCommitResult(annotation_set=canonical, replayed=True)
    if NORMALIZATION_KEY in request.metadata:
        raise AnnotationValidationError(
            f"metadata.{NORMALIZATION_KEY} is reserved for server normalization"
        )
    if ATTRIBUTE_DEFINITIONS_KEY in request.metadata:
        raise AnnotationValidationError(
            f"metadata.{ATTRIBUTE_DEFINITIONS_KEY} is set by the server from COCO categories[].attributes"
        )
    database.assert_task_accepts_format(request.task, request.annotation_format)
    assert_task_matches_media(database.dataset_media_kind(request.dataset_id), request.task)
    inferred = request.supersedes
    if inferred is not None and database.annotation_set(normalized_identifier(inferred)) is not None:
        # Clients only know the id they uploaded; the Live labels are its normalized copy.
        inferred = normalized_identifier(inferred)
    if inferred is None:
        inferred = database.active_sibling_annotation_set(
            request.dataset_id, request.task, request.original_name
        )
    source = request.model_copy(update={"supersedes": inferred})
    content = s3.read_annotation_landing(request.landing_key, max_bytes)
    validate_records(content, request.task, request.annotation_format)
    resolved = resolved_references(database, request, content)
    source_assets = validate_asset_references(
        database, request.dataset_id, list(request.assets)
    )
    images = database.normalization_images(source_assets)
    normalized = normalize_annotation(
        content,
        request.annotation_set_id,
        request.task,
        request.annotation_format,
        request.original_name,
        request.metadata,
        resolved,
        images,
    )
    complete_cvat = (
        request.source_system == "cvat"
        and request.metadata.get("cvat_staged_snapshot") is True
    )
    if inferred is not None and not complete_cvat:
        previous = database.annotation_set(inferred)
        if previous is None:
            raise NotFoundError(
                f"Superseded annotation set does not exist: annotation_set_id={inferred}"
            )
        if request.annotation_format == "coco":
            prior_content = s3.read_object(
                previous.s3_bucket, previous.s3_key, max_bytes, "MAX_ANNOTATION_BYTES"
            )
            if (
                previous.annotation_format == "coco"
                and normalized.annotation_format == "coco"
            ):
                merged = merge_coco(
                    prior_content, normalized.content, database, request.dataset_id
                )
                references = validate_coco(merged)
                merged_resolved, ambiguous, _ = database.resolve_asset_references(
                    request.dataset_id, references
                )
                if ambiguous or references - merged_resolved.keys():
                    raise AnnotationValidationError(
                        "Merged COCO contains unresolved image references"
                    )
                descriptors = database.normalization_images(
                    [bytes.fromhex(value) for value in set(merged_resolved.values())]
                )
                merged_normalized = normalize_annotation(
                    merged,
                    request.annotation_set_id,
                    request.task,
                    "coco",
                    request.original_name,
                    request.metadata,
                    merged_resolved,
                    descriptors,
                )
                normalized = replace(merged_normalized, metadata=normalized.metadata)
                normalized = with_kept_definitions(normalized, previous, merged_normalized)
            elif (
                previous.annotation_format == "jsonl"
                and normalized.annotation_format == "jsonl"
            ):
                prior_rows = read_records(prior_content, "jsonl")
                prior_refs, _, _ = extract_references(
                    prior_content, "jsonl", previous.original_name
                )
                prior_resolved, ambiguous, _ = database.resolve_asset_references(
                    request.dataset_id, prior_refs
                )
                if ambiguous or prior_refs - prior_resolved.keys():
                    raise AnnotationValidationError(
                        "Previous record labels contain unresolved images; normalize Live before updating"
                    )
                from storage_api.annotation_preview import asset_references

                changed = set(request.assets)
                retained = [
                    row
                    for row in prior_rows
                    if not {prior_resolved[value] for value in asset_references(row)}
                    & changed
                ]
                rows = retained + read_records(normalized.content, "jsonl")
                normalized = replace(
                    normalized,
                    content=b"".join(json_bytes(row) + b"\n" for row in rows),
                    assets=sorted(set(previous.assets) | changed),
                )
                normalized = with_kept_definitions(normalized, previous)
            else:
                raise AnnotationValidationError(
                    f"Partial COCO update requires matching canonical formats: previous={previous.annotation_format}, new={normalized.annotation_format}"
                )
        elif request.annotation_format in {"jsonl", "csv", "parquet"}:
            missing = set(previous.assets) - set(request.assets)
            if missing:
                raise AnnotationValidationError(
                    f"Replacing this label file would remove labels for {len(missing)} images; upload the complete file or use a different filename for a partial update"
                )
    if request.task == "key-information-extraction" and normalized.metadata.get("label_scope") == "document":
        dataset = database.dataset(request.dataset_id)
        if dataset is None:
            raise NotFoundError(f"Dataset disappeared during annotation upload: dataset_id={request.dataset_id}")
        schemas = dataset["metadata"].get("kie_schemas")
        if schemas is not None:
            normalized = replace(normalized, content=fill_document_schemas(normalized.content, DatasetKieSchemas.model_validate(schemas)))
    canonical_request = source.model_copy(
        update={
            "annotation_set_id": normalized_identifier(request.annotation_set_id),
            "annotation_format": normalized.annotation_format,
            "media_type": normalized.media_type,
            "original_name": normalized.original_name,
            "original_path": normalized.original_path,
            "metadata": normalized.metadata,
            "assets": normalized.assets,
            "supersedes": request.annotation_set_id,
        }
    )
    canonical_assets = validate_asset_references(
        database, request.dataset_id, normalized.assets
    )
    source_artifact = annotation_artifact(
        s3, database, source, content, source_assets, review_status
    )
    canonical_artifact = annotation_artifact(
        s3,
        database,
        canonical_request,
        normalized.content,
        canonical_assets,
        review_status,
    )
    database.commit_annotation_artifacts([source_artifact, canonical_artifact])
    committed = database.annotation_set_metadata(canonical_request.annotation_set_id)
    if committed is None:
        raise RuntimeError(
            f"Canonical annotation disappeared after commit: annotation_set_id={canonical_request.annotation_set_id}"
        )
    return AnnotationCommitResult(annotation_set=committed, replayed=False)


def with_kept_definitions(normalized: NormalizedAnnotation, *sources: AnnotationSetRow | NormalizedAnnotation) -> NormalizedAnnotation:
    """A partial update keeps the attribute definitions of labels it did not touch; a changed definition is refused."""
    try:
        definitions = merged_definitions([source.metadata.get(ATTRIBUTE_DEFINITIONS_KEY) for source in (*sources, normalized)])
    except AttributeValueError as error:
        raise AnnotationValidationError(str(error)) from error
    metadata = {key: value for key, value in normalized.metadata.items() if key != ATTRIBUTE_DEFINITIONS_KEY}
    return replace(normalized, metadata={**metadata, ATTRIBUTE_DEFINITIONS_KEY: definitions_json(definitions)} if definitions else metadata)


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
        return MatchReport(
            supported=True,
            reason=f"Validated {record_count} text records; no image references required",
            record_count=record_count,
        )
    if request.annotation_format == "coco":
        validate_coco(content)
    references, reason, supported = extract_references(
        content, request.annotation_format, request.original_name
    )
    if not supported:
        dataset_total = database.resolve_asset_references(request.dataset_id, set())[2]
        return MatchReport(
            supported=False, reason=reason, dataset_asset_count=dataset_total
        )
    resolved, ambiguous, dataset_total = database.resolve_asset_references(
        request.dataset_id, references
    )
    return build_report(references, resolved, ambiguous, dataset_total)
