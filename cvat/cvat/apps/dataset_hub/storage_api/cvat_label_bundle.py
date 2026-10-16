"""Partition by annotation meaning, independently of the original CVAT task.

KIE fields stay KIE with or without geometry; QA stays whole-page QA. Ordinary
boxes belong to detection and polygons to segmentation. Sharing a position or
display name does not copy or merge annotations between tasks. Empty scopes are
published too, so relabeling and deletion supersede the previous task's contents.
"""

import json
from typing import cast

from pydantic import JsonValue, TypeAdapter

from storage_api.coco_to_labelstudio import CocoDocument
from storage_api.task_contracts import CVAT_FORMATS

LABEL_PARTITION_REVISION = 2


def partition_labels(content: bytes, scopes: list[str], spatial_task: str) -> dict[str, bytes]:
    """Preserve native provenance and empty scopes so deleted labels cannot reappear."""
    payload = TypeAdapter(dict[str, JsonValue]).validate_json(content)
    document = CocoDocument.model_validate(payload)
    categories = {category.id: category.name for category in document.categories}
    raw_annotations = cast(list[JsonValue], payload["annotations"])
    groups: dict[str, list[JsonValue]] = {scope: [] for scope in scopes if scope in CVAT_FORMATS}
    for annotation, raw in zip(document.annotations, raw_annotations, strict=True):
        field = annotation.document_annotation
        if annotation.label_task == "image-classification":
            task = "image-classification"
        elif categories.get(annotation.category_id) == "OCR" and annotation.bbox is None and not annotation.segmentation and annotation.cvat_geometry is None:
            task = "text-recognition"
        elif field is not None:
            task = "key-information-extraction" if field.kind == "kie" else "visual-question-answering"
        elif annotation.segmentation:
            task = "image-segmentation"
        else:
            task = spatial_task if spatial_task in {"object-detection", "zero-shot-object-detection", "text-detection"} else "object-detection"
        groups.setdefault(task, []).append(raw)
    return {task: json.dumps({**payload, "annotations": annotations}, ensure_ascii=False).encode()
            for task, annotations in sorted(groups.items())}
