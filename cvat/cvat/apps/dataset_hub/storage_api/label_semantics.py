"""Versioned semantic normalization shared by indexes and label comparisons."""

import json
from pydantic import JsonValue
from storage_api.workspace_models import ImageLabels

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
        if entry.annotation_format == "coco" and isinstance(label, dict) and isinstance(label.get("annotations"), list):
            for annotation in label["annotations"]:
                if not isinstance(annotation, dict):
                    raise ValueError("Stored COCO annotation must be an object")
                content: dict[str, JsonValue] = {
                    "category": annotation.get("category_name", annotation.get("category_id")),
                    "bbox": annotation.get("bbox"),
                    "segmentation": annotation.get("segmentation") or [],
                    "iscrowd": annotation.get("iscrowd", 0),
                    **{key: annotation[key] for key in ("keypoints", "num_keypoints", "text", "attributes", "cvat_geometry", "document_annotation") if key in annotation},
                }
                values.append(json.dumps(normalize_geometry([entry.task, content]), sort_keys=True, separators=(",", ":")))
        else:
            values.append(json.dumps([entry.task, entry.annotation_format, label], sort_keys=True, separators=(",", ":")))
    return sorted(values)



