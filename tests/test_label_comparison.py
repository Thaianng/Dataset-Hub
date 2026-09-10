from datetime import datetime, timezone
from uuid import UUID

import pytest
from pydantic import JsonValue

from storage_api.routers.version_diff import label_content
from storage_api.workspace_models import ImageLabels


def labels(annotation: dict[str, JsonValue]) -> list[ImageLabels]:
    return [ImageLabels(annotation_set_id=UUID(int=1), task="object-detection", source_system="test",
        created_by="test", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), review_status="pending",
        annotation_format="coco", label={"annotations": [annotation]})]


def test_coco_cvat_roundtrip_compares_annotation_content() -> None:
    original = {"id": 1, "category_id": 9, "category_name": "text", "bbox": [10, 20, 80.77, 26.68],
        "area": 2154.94, "score": 1, "reading_order": 2, "raw_label": "paragraph",
        "polygon_points": [[10, 20], [90.77, 20], [90.77, 46.68], [10, 46.68]]}
    exported = {"id": 5, "category_id": 51, "category_name": "text", "bbox": [10.0, 20.0, 80.76999999999998, 26.680000000000064],
        "area": 2154.9436000000046, "iscrowd": 0, "segmentation": [], "cvat_shape_ids": [100]}
    assert label_content(labels(original)) == label_content(labels(exported))


@pytest.mark.parametrize("change", [
    {"category_name": "table"}, {"bbox": [10, 20, 30.001, 40]},
    {"segmentation": [[10, 20, 40, 20, 20, 60]]}, {"iscrowd": 1},
    {"text": "updated"}, {"attributes": {"verified": True}},
])
def test_real_annotation_changes_remain_visible(change: dict[str, JsonValue]) -> None:
    original = {"category_name": "text", "bbox": [10, 20, 30, 40]}
    assert label_content(labels(original)) != label_content(labels({**original, **change}))
