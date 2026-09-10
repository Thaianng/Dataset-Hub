"""COCO integrity checks preserve negative images and reject broken labels."""

import json

import pytest

from storage_api.coco_validation import validate_coco
from storage_api.errors import AnnotationValidationError


@pytest.mark.parametrize("annotation", [
    {"id": 1, "image_id": 2, "category_id": 1},
    {"id": 1, "image_id": 1, "category_id": 2},
    {"id": 1, "image_id": 1, "category_id": 1, "bbox": [0, 0, -1, 2]},
    {"id": 1, "image_id": 1, "category_id": 1, "bbox": [0, 0, float("nan"), 2]},
    {"id": 1, "image_id": 1, "category_id": 1, "segmentation": [[0, 0, 1]]},
])
def test_rejects_invalid_annotation(annotation: dict[str, object]) -> None:
    content = json.dumps({
        "images": [{"id": 1, "file_name": "page.png"}],
        "categories": [{"id": 1, "name": "object"}], "annotations": [annotation],
    }).encode()
    with pytest.raises(AnnotationValidationError):
        validate_coco(content)


def test_negative_image_and_duplicate_ids() -> None:
    image = {"id": 1, "file_name": "negative.png"}
    assert validate_coco(json.dumps({"images": [image], "annotations": [], "categories": []}).encode()) == {"negative.png"}
    with pytest.raises(AnnotationValidationError, match="duplicate IDs"):
        validate_coco(json.dumps({"images": [image, image], "annotations": [], "categories": []}).encode())
