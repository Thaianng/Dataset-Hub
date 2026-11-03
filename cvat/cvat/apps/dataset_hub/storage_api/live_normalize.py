"""Normalize effective Live labels while leaving frozen manifests and source bytes intact."""

from dataclasses import replace
from uuid import UUID

from pydantic import TypeAdapter
from storage_api.annotation import annotation_artifact
from storage_api.annotation_match import extract_references
from storage_api.annotation_normalize import (
    JSON_OBJECT,
    JSON_OBJECTS,
    NORMALIZATION_KEY,
    json_bytes,
    normalize_annotation,
    normalized_identifier,
    read_records,
)
from storage_api.annotation_preview import asset_references
from storage_api.cvat_sync import checkpoint_cvat
from storage_api.db.annotations import (
    ACTIVE_ANNOTATION_SET_CONDITION,
    EFFECTIVE_ANNOTATION_SET_CONDITION,
    AnnotationSetRow,
)
from storage_api.db.assets import resolve_reference_rows
from storage_api.deps import StorageContext
from storage_api.errors import AnnotationValidationError, ConflictError, NotFoundError
from storage_api.models import AnnotationCommitRequest
from storage_api.normalization_models import NormalizationReport, NormalizedAnnotation


def effective_live_sets(
    storage: StorageContext, dataset_id: UUID
) -> dict[UUID, list[str]]:
    with storage.database.comparison_connection() as connection:
        rows = connection.execute(
            f"""
            SELECT s.annotation_set_id,array_agg(DISTINCT encode(member.content_sha256,'hex'))
            FROM annotation_sets s JOIN annotation_set_assets member USING(annotation_set_id)
            WHERE s.dataset_id=%s AND s.review_status IN ('accepted','pending')
                AND {ACTIVE_ANNOTATION_SET_CONDITION.format(alias="s")}
                AND {EFFECTIVE_ANNOTATION_SET_CONDITION.format(alias="s", asset="member.content_sha256")}
                AND EXISTS (SELECT 1 FROM image_aliases a WHERE a.dataset_id=s.dataset_id
                    AND a.content_sha256=member.content_sha256 AND a.discarded_at IS NULL AND a.superseded_by IS NULL)
            GROUP BY s.annotation_set_id ORDER BY s.annotation_set_id
        """,
            (dataset_id,),
        ).fetchall()
    return {
        identifier: TypeAdapter(list[str]).validate_python(hashes)
        for identifier, hashes in rows
    }


def selected_content(
    content: bytes, annotation_format: str, resolved: dict[str, str], selected: set[str]
) -> bytes:
    """Keep the labels currently authoritative for selected live images."""
    if annotation_format == "coco":
        document = JSON_OBJECT.validate_json(content)
        images = [
            image
            for image in JSON_OBJECTS.validate_python(document["images"])
            if resolved.get(str(image["file_name"])) in selected
        ]
        identifiers = {image["id"] for image in images}
        annotations = []
        for label in JSON_OBJECTS.validate_python(document["annotations"]):
            scope = label.get("document_scope")
            if isinstance(scope, dict):
                retained = [identifier for identifier in scope["image_ids"] if identifier in identifiers]
                if retained:
                    annotations.append({**label, "image_id": retained[0], "document_scope": {**scope, "image_ids": retained}})
            elif label["image_id"] in identifiers:
                annotations.append(label)
        return json_bytes({**document, "images": images, "annotations": annotations})
    if annotation_format in {"jsonl", "csv", "parquet"}:
        rows = []
        for row in read_records(content, annotation_format):
            references = set(asset_references(row))
            hashes = {resolved[value] for value in references if value in resolved}
            if not hashes & selected and references:
                continue
            if references - resolved.keys() or (
                hashes & selected and hashes - selected
            ):
                raise AnnotationValidationError(
                    f"A multi-image record spans current and removed/overridden assets; resolve this record before normalization: hashes={sorted(hashes)}, live={sorted(hashes & selected)}"
                )
            if not hashes or hashes <= selected:
                rows.append(row)
        if annotation_format == "parquet":
            import io

            import pyarrow as arrow
            from pyarrow import parquet

            output = io.BytesIO()
            parquet.write_table(arrow.Table.from_pylist(rows), output)
            return output.getvalue()
        if annotation_format == "csv":
            raise AnnotationValidationError(
                "Legacy CSV migration requires an explicit JSONL conversion; reupload it using the current upload path"
            )
        return b"".join(json_bytes(row) + b"\n" for row in rows)
    return content


def prepare_live_annotation(
    storage: StorageContext, source: AnnotationSetRow, hashes: list[str]
) -> NormalizedAnnotation:
    content = storage.s3.read_object(
        source.s3_bucket,
        source.s3_key,
        storage.settings.max_annotation_bytes,
        "MAX_ANNOTATION_BYTES",
    )
    references, reason, supported = extract_references(
        content, source.annotation_format, source.original_name
    )
    if not supported:
        raise AnnotationValidationError(
            f"Cannot normalize Live annotation: id={source.annotation_set_id}, reason={reason}"
        )
    selected = set(hashes)
    reference_rows = storage.database.annotation_reference_rows(
        source.dataset_id, source.annotation_set_id
    )
    if "merge_source_annotation_set_id" not in source.metadata:
        current = storage.database.aliases_by_content(
            source.dataset_id, [bytes.fromhex(value) for value in selected]
        )
        reference_rows = [
            *reference_rows,
            *[
                (row.original_path, row.original_name, row.content_sha256)
                for row in current
            ],
        ]
    resolved, ambiguous = resolve_reference_rows(references, reference_rows)
    missing_images = selected - set(resolved.values())
    if missing_images:
        raise AnnotationValidationError(
            f"Live image references cannot be resolved: id={source.annotation_set_id}, missing_hashes={sorted(missing_images)[:20]}, ambiguous={ambiguous[:20]}"
        )
    filtered = selected_content(content, source.annotation_format, resolved, selected)
    retained = {
        reference: digest
        for reference, digest in resolved.items()
        if digest in selected
    }
    metadata = {
        key: value
        for key, value in source.metadata.items()
        if key not in {"cvat_staged_snapshot", "cvat_pending_snapshot"}
    }
    images = storage.database.normalization_images(
        [bytes.fromhex(value) for value in selected]
    )
    normalized = normalize_annotation(
        filtered,
        source.annotation_set_id,
        source.task,
        source.annotation_format,
        source.original_name,
        metadata,
        retained,
        images,
    )
    provenance = normalized.metadata[NORMALIZATION_KEY]
    if not isinstance(provenance, dict):
        raise TypeError("Normalization provenance must be a JSON object")
    return replace(
        normalized,
        metadata={
            **normalized.metadata,
            NORMALIZATION_KEY: {
                **provenance,
                "source_sha256": source.content_sha256,
                "live_scope": True,
                "excluded_source_references": len(references) - len(retained),
            },
        },
    )


def normalize_live(
    storage: StorageContext, dataset_id: UUID, actor: str
) -> NormalizationReport:
    lock = storage.database.wait_for_dataset_version_lock(dataset_id, 60)
    normalized_count, unchanged, source_bytes, canonical_bytes = 0, 0, 0, 0
    try:
        checkpoint_cvat(storage, dataset_id, actor)
        selected_sets = effective_live_sets(storage, dataset_id)
        for identifier, hashes in selected_sets.items():
            source = storage.database.annotation_set(identifier)
            if source is None:
                raise NotFoundError(
                    f"Live annotation disappeared: annotation_set_id={identifier}"
                )
            if NORMALIZATION_KEY in source.metadata:
                unchanged += 1
                continue
            canonical_id = normalized_identifier(identifier)
            if storage.database.annotation_set_metadata(canonical_id) is not None:
                raise ConflictError(
                    f"Canonical child already exists but its source is active; inspect revert state before normalization: source={identifier}, canonical={canonical_id}"
                )
            normalized = prepare_live_annotation(storage, source, hashes)
            request = AnnotationCommitRequest(
                annotation_set_id=canonical_id,
                dataset_id=dataset_id,
                task=source.task,
                annotation_format=normalized.annotation_format,
                media_type=normalized.media_type,
                source_system=source.source_system,
                original_name=normalized.original_name,
                original_path=normalized.original_path,
                landing_key=source.landing_key,
                created_by=source.created_by,
                assets=hashes,
                metadata=normalized.metadata,
                supersedes=identifier,
            )
            artifact = annotation_artifact(
                storage.s3,
                storage.database,
                request,
                normalized.content,
                [bytes.fromhex(value) for value in hashes],
                source.review_status,
            )
            storage.database.commit_annotation_artifacts([artifact])
            normalized_count += 1
            source_bytes += source.size_bytes
            canonical_bytes += len(normalized.content)
        return NormalizationReport(
            dataset_id=dataset_id,
            normalized_sets=normalized_count,
            unchanged_sets=unchanged,
            source_bytes=source_bytes,
            canonical_bytes=canonical_bytes,
        )
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)
