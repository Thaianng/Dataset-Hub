"""Versioned semantic normalization shared by indexes and label comparisons."""

import json
from pydantic import JsonValue
from storage_api.workspace_models import ImageLabels
from storage_api.task_contracts import Classification, VisualQA, is_empty_checkpoint

def normalize_geometry(value: JsonValue) -> JsonValue:
    """Normalize sub-micropixel float noise from CVAT's corner-to-width conversion."""
    if isinstance(value, float):
        rounded = round(value, 6)
        return int(rounded) if rounded.is_integer() else rounded
    if isinstance(value, list):
        return [normalize_geometry(item) for item in value]
    if isinstance(value, dict):
        return {key: normalize_geometry(item) for key, item in value.items()}
    return value


def label_content(labels: list[ImageLabels]) -> list[str]:
    values: list[str] = []
    for entry in labels:
        label = entry.label
        if is_empty_checkpoint(label):
            continue
        if entry.task == "image-classification" and entry.annotation_format in {"jsonl", "csv"}:
            if entry.annotation_format == "csv" and isinstance(label, dict) and isinstance(label.get("labels"), str):
                label = {**label, "labels": json.loads(label["labels"])}
            # Same shape as the COCO tag a CVAT sync stores, so a JSONL and a COCO copy compare equal.
            attributes = label.get("attributes") if isinstance(label, dict) and isinstance(label.get("attributes"), dict) else {}
            for category in Classification.model_validate(label).labels:
                values.append(json.dumps({"category": category, "bbox": None, "segmentation": [], "iscrowd": 0,
                    **({"attributes": attributes[category]} if category in attributes else {})}, sort_keys=True, separators=(",", ":")))
            continue
        if entry.task == "visual-question-answering" and entry.annotation_format == "jsonl" and isinstance(label, dict) and "question" in label:
            record = VisualQA.model_validate(label)
            values.append(json.dumps({"category": "QA", "bbox": None, "segmentation": [], "iscrowd": 0,
                "text": record.answer, "document_annotation": {"kind": "qa", "key": record.question},
                **({"attributes": label["attributes"]} if "attributes" in label else {})}, sort_keys=True, separators=(",", ":")))
            continue
        if entry.task == "text-recognition" and entry.annotation_format == "jsonl":
            if not isinstance(label, dict) or not isinstance(label.get("text"), str):
                raise ValueError("OCR label requires a text string")
            values.append(json.dumps({"category": "OCR", "bbox": None, "segmentation": [],
                "iscrowd": 0, "text": label["text"], **({"attributes": label["attributes"]} if "attributes" in label else {})},
                sort_keys=True, separators=(",", ":")))
            continue
        if entry.annotation_format == "coco" and isinstance(label, dict) and isinstance(label.get("annotations"), list):
            for annotation in label["annotations"]:
                if not isinstance(annotation, dict):
                    raise ValueError("Stored COCO annotation must be an object")
                content: dict[str, JsonValue] = {
                    "category": str(annotation["document_annotation"]["kind"]).upper() if isinstance(annotation.get("document_annotation"), dict) else annotation.get("category_name", annotation.get("category_id")),
                    "bbox": annotation.get("bbox"),
                    "segmentation": annotation.get("segmentation") or [],
                    "iscrowd": annotation.get("iscrowd", 0),
                    **{key: annotation[key] for key in ("keypoints", "num_keypoints", "text", "attributes", "cvat_geometry", "document_annotation", "document_scope", "kie_schema") if key in annotation},
                }
                values.append(json.dumps(normalize_geometry(content), sort_keys=True, separators=(",", ":")))
        else:
            values.append(json.dumps([entry.task, entry.annotation_format, label], sort_keys=True, separators=(",", ":")))
    return sorted(values)

