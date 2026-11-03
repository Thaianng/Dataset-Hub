"""Normalize stored annotation files into bounded rows for the web viewer."""

import csv
import io
import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import cast
from xml.etree import ElementTree

import pyarrow.parquet as parquet
from pydantic import JsonValue
from pydantic_core import from_json

from storage_api.errors import AnnotationPreviewError

IMAGE_KEYS = ("file_name", "filename", "image", "images", "image_path", "img_path", "path", "assets", "target_image")
ScalarId = str | int | float | bool


@dataclass(frozen=True)
class PreviewRecord:
    asset_reference: str | None
    label: JsonValue


@dataclass(frozen=True)
class PreviewResult:
    rows: list[PreviewRecord]
    total_rows: int


def serialize_value(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    raise TypeError(
        f"annotation preview value is not JSON serializable: type={type(value).__name__}"
    )


def json_value(value: object) -> JsonValue:
    return cast(JsonValue, json.loads(json.dumps(value, default=serialize_value)))


def asset_references(record: dict[str, object]) -> list[str]:
    """Return every image in a record, including pages shared by one conversation."""
    references: list[str] = []
    for key in IMAGE_KEYS:
        value = record.get(key)
        if isinstance(value, str) and value:
            references.append(value)
        elif isinstance(value, list):
            if not all(isinstance(item, str) and item for item in value):
                raise AnnotationPreviewError(f"Image references must be nonempty strings: field={key}")
            references.extend(cast(list[str], value))
    return list(dict.fromkeys(references))


def record_rows(record: dict[str, object]) -> list[PreviewRecord]:
    label = json_value(record)
    return [PreviewRecord(reference, label) for reference in asset_references(record)] or [PreviewRecord(None, label)]


def scalar_id(value: object) -> ScalarId | None:
    if isinstance(value, (str, int, float, bool)):
        return value
    return None


def parse_coco(content: bytes, limit: int | None, allowed_references: set[str] | None) -> PreviewResult:
    document = from_json(content)
    if not isinstance(document, dict):
        raise AnnotationPreviewError("COCO root must be a JSON object")
    images = document.get("images")
    annotations = document.get("annotations", [])
    categories = document.get("categories", [])
    if not isinstance(images, list) or not isinstance(annotations, list):
        raise AnnotationPreviewError("COCO must contain image and annotation arrays")

    category_names: dict[ScalarId, str] = {}
    if isinstance(categories, list):
        for raw_category in categories:
            if not isinstance(raw_category, dict):
                continue
            category_id = scalar_id(raw_category.get("id"))
            name = raw_category.get("name")
            if category_id is not None and isinstance(name, str):
                category_names[category_id] = name

    selected_images = [
        raw_image
        for raw_image in images
        if isinstance(raw_image, dict)
        and (
            allowed_references is None
            or (
                isinstance(raw_image.get("file_name"), str)
                and raw_image["file_name"] in allowed_references
            )
        )
    ]
    preview_images = selected_images[:limit]
    preview_image_ids = {
        image_id
        for raw_image in preview_images
        if (image_id := scalar_id(raw_image.get("id"))) is not None
    }
    annotations_by_image: dict[ScalarId, list[JsonValue]] = {}
    for raw_annotation in annotations:
        if not isinstance(raw_annotation, dict):
            continue
        image_id = scalar_id(raw_annotation.get("image_id"))
        scope = raw_annotation.get("document_scope")
        image_ids = scope["image_ids"] if isinstance(scope, dict) else [image_id]
        normalized = dict(raw_annotation)
        category_name = category_names.get(scalar_id(raw_annotation.get("category_id")))
        if category_name is not None:
            normalized["category_name"] = category_name
        for target in image_ids:
            if target in preview_image_ids:
                annotations_by_image.setdefault(target, []).append(json_value(normalized))

    rows: list[PreviewRecord] = []
    for raw_image in preview_images:
        if not isinstance(raw_image, dict):
            continue
        image_id = scalar_id(raw_image.get("id"))
        reference = raw_image.get("file_name")
        rows.append(
            PreviewRecord(
                asset_reference=reference if isinstance(reference, str) else None,
                label=json_value(
                    {
                        "image": raw_image,
                        "annotations": annotations_by_image.get(image_id, []),
                    }
                ),
            )
        )
    return PreviewResult(rows=rows, total_rows=len(selected_images))


def parse_jsonl(content: bytes, limit: int | None, allowed_references: set[str] | None) -> PreviewResult:
    records: list[PreviewRecord] = []
    for line_number, raw_line in enumerate(content.decode("utf-8-sig").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise AnnotationPreviewError(f"JSONL row must be an object: line={line_number}")
        records.extend(row for row in record_rows(value)
            if allowed_references is None or row.asset_reference is None or row.asset_reference in allowed_references)
    return PreviewResult(
        rows=records[:limit],
        total_rows=len(records),
    )


def parse_csv(content: bytes, limit: int | None, allowed_references: set[str] | None) -> PreviewResult:
    records = [entry for row in csv.DictReader(io.StringIO(content.decode("utf-8-sig"))) for entry in record_rows(dict(row))]
    if allowed_references is not None:
        records = [
            record
            for record in records
            if record.asset_reference is None or record.asset_reference in allowed_references
        ]
    return PreviewResult(
        rows=records[:limit],
        total_rows=len(records),
    )


def parse_yolo(content: bytes, original_name: str) -> PreviewResult:
    labels: list[JsonValue] = []
    for line_number, raw_line in enumerate(content.decode("utf-8-sig").splitlines(), start=1):
        parts = raw_line.strip().split()
        if not parts:
            continue
        if len(parts) < 5:
            raise AnnotationPreviewError(
                f"YOLO row must have at least five values: line={line_number}, values={parts!r}"
            )
        labels.append(
            json_value(
                {
                    "class_id": parts[0],
                    "center_x": parts[1],
                    "center_y": parts[2],
                    "width": parts[3],
                    "height": parts[4],
                    "extra": parts[5:],
                }
            )
        )
    return PreviewResult(
        rows=[PreviewRecord(original_name, json_value({"objects": labels}))],
        total_rows=1,
    )


def xml_text(element: ElementTree.Element, path: str) -> str | None:
    value = element.findtext(path)
    return value.strip() if value else None


def parse_voc(content: bytes, original_name: str) -> PreviewResult:
    root = ElementTree.fromstring(content)
    objects: list[JsonValue] = []
    for item in root.findall("object"):
        objects.append(
            json_value(
                {
                    "label": xml_text(item, "name"),
                    "pose": xml_text(item, "pose"),
                    "truncated": xml_text(item, "truncated"),
                    "difficult": xml_text(item, "difficult"),
                    "bbox": {
                        "xmin": xml_text(item, "bndbox/xmin"),
                        "ymin": xml_text(item, "bndbox/ymin"),
                        "xmax": xml_text(item, "bndbox/xmax"),
                        "ymax": xml_text(item, "bndbox/ymax"),
                    },
                }
            )
        )
    reference = xml_text(root, "filename") or original_name
    return PreviewResult(
        rows=[PreviewRecord(reference, json_value({"objects": objects}))],
        total_rows=1,
    )


def parse_parquet(content: bytes, limit: int | None, allowed_references: set[str] | None) -> PreviewResult:
    table = parquet.read_table(io.BytesIO(content))
    records = [entry for record in table.to_pylist() for entry in record_rows(record)
        if allowed_references is None or entry.asset_reference is None or entry.asset_reference in allowed_references]
    return PreviewResult(
        rows=records[:limit],
        total_rows=len(records),
    )


def parse_annotation_preview(
    content: bytes,
    annotation_format: str,
    original_name: str,
    limit: int | None,
    allowed_references: set[str] | None,
) -> PreviewResult:
    try:
        if annotation_format == "coco":
            return parse_coco(content, limit, allowed_references)
        if annotation_format == "jsonl":
            return parse_jsonl(content, limit, allowed_references)
        if annotation_format == "csv":
            return parse_csv(content, limit, allowed_references)
        if annotation_format == "yolo":
            return parse_yolo(content, original_name)
        if annotation_format == "voc-xml":
            return parse_voc(content, original_name)
        if annotation_format == "parquet":
            return parse_parquet(content, limit, allowed_references)
        if annotation_format == "mask-png":
            return PreviewResult(
                rows=[PreviewRecord(original_name, {"mask_file": original_name})],
                total_rows=1,
            )
        raise AnnotationPreviewError(
            f"annotation preview is not supported: annotation_format={annotation_format!r}"
        )
    except AnnotationPreviewError:
        raise
    except (
        csv.Error,
        json.JSONDecodeError,
        TypeError,
        UnicodeDecodeError,
        ValueError,
        ElementTree.ParseError,
    ) as error:
        raise AnnotationPreviewError(
            f"annotation content cannot be parsed: annotation_format={annotation_format!r}, "
            f"error={type(error).__name__}: {error}"
        ) from error
