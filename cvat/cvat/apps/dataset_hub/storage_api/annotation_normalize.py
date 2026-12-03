"""Normalize labels without changing their text, geometry or source artifacts."""

import csv
import hashlib
import io
import json
from uuid import NAMESPACE_URL, UUID, uuid5

import pyarrow as arrow
from pyarrow import parquet
from pydantic import JsonValue, TypeAdapter, ValidationError
from storage_api.canonical_paths import canonical_image_path
from storage_api.coco_document import CocoDocument
from storage_api.coco_validation import validate_coco
from storage_api.errors import AnnotationValidationError
from storage_api.normalization_contract import COCO_TASKS
from storage_api.normalization_models import NormalizationImage, NormalizedAnnotation
from storage_api.task_contracts import Conversation, validate_records
from storage_api.cvat_attributes import ATTRIBUTE_DEFINITIONS_KEY, AttributeValueError, coco_definitions, definitions_json

NORMALIZATION_VERSION = 1
NORMALIZATION_KEY = "hub_normalization"
MEDIA_TYPES: dict[str, str] = {
    "coco": "application/json",
    "jsonl": "application/x-ndjson",
    "parquet": "application/vnd.apache.parquet",
    "mask-png": "image/png",
}
JSON_OBJECT = TypeAdapter(dict[str, JsonValue])
JSON_OBJECTS = TypeAdapter(list[dict[str, JsonValue]])


def normalized_identifier(source_id: UUID) -> UUID:
    return uuid5(
        NAMESPACE_URL, f"dataset-hub/normalization/{NORMALIZATION_VERSION}/{source_id}"
    )


def json_bytes(value: JsonValue) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def read_records(content: bytes, annotation_format: str) -> list[dict[str, JsonValue]]:
    try:
        if annotation_format == "jsonl":
            return [
                JSON_OBJECT.validate_json(line)
                for line in content.splitlines()
                if line.strip()
            ]
        if annotation_format == "parquet":
            return JSON_OBJECTS.validate_python(
                parquet.read_table(io.BytesIO(content)).to_pylist()
            )
        if annotation_format == "csv":
            rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
            if any(
                key is None or value is None
                for row in rows
                for key, value in row.items()
            ):
                raise AnnotationValidationError(
                    "CSV rows must have exactly the columns declared in the header"
                )
            return JSON_OBJECTS.validate_python(
                [
                    {
                        key: json.loads(value) if value.startswith("[") else value
                        for key, value in row.items()
                    }
                    for row in rows
                ]
            )
    except (
        ValidationError,
        json.JSONDecodeError,
        UnicodeDecodeError,
        arrow.ArrowInvalid,
    ) as error:
        raise AnnotationValidationError(
            f"Cannot normalize record labels: format={annotation_format}, error={error}"
        ) from error
    raise AnnotationValidationError(
        f"No record reader for annotation_format={annotation_format}"
    )


def canonical_reference(
    reference: str, resolved: dict[str, str], images: dict[str, NormalizationImage]
) -> str:
    digest = resolved.get(reference)
    if digest is None or digest not in images:
        raise AnnotationValidationError(
            f"Cannot normalize an unresolved image reference: reference={reference!r}"
        )
    return canonical_image_path(digest, images[digest].mime)


def rewrite_record(
    record: dict[str, JsonValue],
    resolved: dict[str, str],
    images: dict[str, NormalizationImage],
) -> dict[str, JsonValue]:
    from storage_api.annotation_preview import IMAGE_KEYS

    result = dict(record)
    if "conversations" in record:
        conversation = Conversation.model_validate(record)
        result = {key: value for key, value in result.items() if key != "conversations"}
        result["messages"] = [
            {"role": message.role, "content": message.content}
            for message in conversation.messages
        ]
    for key in IMAGE_KEYS:
        value = record.get(key)
        if isinstance(value, str):
            result[key] = canonical_reference(value, resolved, images)
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            result[key] = [
                canonical_reference(str(item), resolved, images) for item in value
            ]
    return result


def shown_images(images: dict[str, NormalizationImage], metadata: dict[str, JsonValue]) -> dict[str, NormalizationImage]:
    """Labels drawn on a corrected image (recorded in their metadata) have the corrected image's size."""
    from storage_api.image_orientation import label_orientation, mapping

    result = {}
    for digest, image in images.items():
        orientation = label_orientation(metadata, digest)
        if orientation != 1 and image.width is not None and image.height is not None:
            width, height = mapping(orientation, image.width, image.height).output_size
            image = image.model_copy(update={"width": width, "height": height})
        result[digest] = image
    return result


def rewrite_coco(
    content: bytes, resolved: dict[str, str], images: dict[str, NormalizationImage]
) -> bytes:
    validate_coco(content)
    payload = JSON_OBJECT.validate_json(content)
    source_images = JSON_OBJECTS.validate_python(payload["images"])
    rewritten: list[JsonValue] = []
    for source in source_images:
        reference = str(source["file_name"])
        path = canonical_reference(reference, resolved, images)
        image = images[resolved[reference]]
        if ("width" in source and source["width"] != image.width) or (
            "height" in source and source["height"] != image.height
        ):
            raise AnnotationValidationError(
                f"COCO dimensions differ from stored image: file_name={reference!r}, expected={image.width}x{image.height}, source={source.get('width')}x{source.get('height')}"
            )
        rewritten.append(
            {**source, "file_name": path, "width": image.width, "height": image.height}
        )
    return json_bytes({**payload, "images": rewritten})


def coco_records(content: bytes, task: str) -> list[dict[str, JsonValue]]:
    document = CocoDocument.model_validate_json(content)
    categories = {category.id: category.name for category in document.categories}
    rows: list[dict[str, JsonValue]] = []
    grouped = {}
    for annotation in document.annotations:
        grouped.setdefault(annotation.image_id, []).append(annotation)
    for image in document.images:
        labels = grouped.get(image.id, [])
        if not labels:
            rows.append({"file_name": image.file_name, "annotations": []})
            continue
        if any(
            label.bbox is not None or label.segmentation or label.cvat_geometry
            for label in labels
        ):
            raise AnnotationValidationError(
                f"COCO task={task} contains spatial annotations; use a spatial dataset task to preserve them: image_id={image.id}"
            )
        if task == "image-classification":
            if labels:
                attributes: dict[str, JsonValue] = {}
                for label in labels:
                    name = categories[label.category_id]
                    if label.attributes is not None:
                        if attributes.get(name, label.attributes) != label.attributes:
                            raise AnnotationValidationError(
                                f"Image has two {name!r} tags with different attributes: image_id={image.id}"
                            )
                        attributes[name] = label.attributes
                rows.append(
                    {
                        "file_name": image.file_name,
                        "labels": list(
                            dict.fromkeys(
                                categories[label.category_id] for label in labels
                            )
                        ),
                        **({"attributes": attributes} if attributes else {}),
                    }
                )
        elif task == "text-recognition":
            for label in labels:
                if label.text is None:
                    raise AnnotationValidationError(
                        f"OCR COCO requires text: annotation_id={label.id}"
                    )
                rows.append({"file_name": image.file_name, "text": label.text,
                             **({"attributes": label.attributes} if label.attributes is not None else {})})
        elif task == "visual-question-answering":
            for label in labels:
                field = label.document_annotation
                if field is None or field.kind != "qa" or label.text is None:
                    raise AnnotationValidationError(
                        f"VQA COCO requires document_annotation.kind=qa, key and text: annotation_id={label.id}"
                    )
                rows.append(
                    {
                        "file_name": image.file_name,
                        "question": field.key,
                        "answer": label.text,
                        **({"attributes": label.attributes} if label.attributes is not None else {}),
                    }
                )
        else:
            raise AnnotationValidationError(
                f"Cannot normalize COCO to records: task={task}"
            )
    return rows


def normalize_annotation(
    content: bytes,
    source_id: UUID,
    task: str,
    annotation_format: str,
    original_name: str,
    metadata: dict[str, JsonValue],
    resolved: dict[str, str],
    images: dict[str, NormalizationImage],
) -> NormalizedAnnotation:
    label_scope = "page"
    if annotation_format == "coco":
        canonical = rewrite_coco(content, resolved, shown_images(images, metadata))
        try:
            definitions = coco_definitions(JSON_OBJECT.validate_json(canonical))
        except AttributeValueError as error:
            raise AnnotationValidationError(str(error)) from error
        if definitions:
            # Record and per-image views drop COCO categories; CVAT provisioning reads the definitions here.
            metadata = {**metadata, ATTRIBUTE_DEFINITIONS_KEY: definitions_json(definitions)}
        annotations = CocoDocument.model_validate_json(canonical).annotations
        scoped = [annotation for annotation in annotations if annotation.document_scope is not None]
        if scoped and (len(scoped) != len(annotations) or task != "key-information-extraction"):
            raise AnnotationValidationError("Document-scoped KIE must be uploaded as a separate key-information-extraction artifact; keep page annotations in their own artifact")
        if scoped:
            label_scope = "document"
        if task in COCO_TASKS:
            target = "coco"
        else:
            target = "jsonl"
            canonical = b"".join(
                json_bytes(row) + b"\n" for row in coco_records(canonical, task)
            )
    elif annotation_format in {"jsonl", "csv", "parquet"}:
        validate_records(content, task, annotation_format)
        rows = [
            rewrite_record(row, resolved, images)
            for row in read_records(content, annotation_format)
        ]
        for index, row in enumerate(rows, 1):
            if row.get("attributes") not in (None, "", {}):
                # Records cannot declare attribute types, so CVAT could not recreate them.
                raise AnnotationValidationError(
                    f"Record row {index} has attributes; upload these labels as COCO with "
                    "categories[].attributes definitions and annotations[].attributes values"
                )
        if task in COCO_TASKS:
            raise AnnotationValidationError(
                f"Task={task} requires COCO or its supported spatial converter, not arbitrary record JSON"
            )
        if task in {"image-feature-extraction", "depth-estimation"}:
            target = "parquet"
            output = io.BytesIO()
            parquet.write_table(arrow.Table.from_pylist(rows), output)
            canonical = output.getvalue()
        else:
            target = "jsonl"
            canonical = b"".join(json_bytes(row) + b"\n" for row in rows)
    elif annotation_format in {"yolo", "voc-xml", "mask-png"}:
        from storage_api.spatial_normalize import normalize_spatial

        canonical, target = normalize_spatial(
            content, task, annotation_format, original_name, metadata, resolved, images
        )
    else:
        raise AnnotationValidationError(
            f"No canonical converter: task={task}, format={annotation_format}"
        )
    if target == "coco":
        validate_coco(canonical)
        metadata = {**metadata, "label_scope": label_scope}
        extension = "coco.json"
    elif target == "mask-png":
        validate_records(canonical, task, target)
        extension = "png"
    else:
        # A CVAT checkpoint can deliberately contain no labels for an image.
        if canonical.strip():
            validate_records(canonical, task, target)
        extension = target
    name = f"{source_id}.{extension}"
    provenance: dict[str, JsonValue] = {
        "version": NORMALIZATION_VERSION,
        "source_annotation_set_id": str(source_id),
        "source_format": annotation_format,
        "source_name": original_name,
        "source_sha256": hashlib.sha256(content).hexdigest(),
        "image_path": "images/<sha256>.<extension>",
    }
    return NormalizedAnnotation(
        content=canonical,
        annotation_format=target,
        media_type=MEDIA_TYPES[target],
        original_name=name,
        original_path=f"{task}/{name}",
        assets=sorted(set(resolved.values())),
        metadata={**metadata, NORMALIZATION_KEY: provenance},
    )
