"""Unit test cho storage_api/labelstudio_labelconfig.py.

Không mock gì: module này chỉ sinh chuỗi XML từ tên task + danh sách nhãn.
"""

from __future__ import annotations

import re
from xml.etree import ElementTree

import pytest

from storage_api.labelstudio_labelconfig import (
    DEFAULT_LABELS,
    UnsupportedTaskError,
    build_label_config,
    categories_from_coco,
    supported_tasks,
)


class TestBuildLabelConfig:
    def test_object_detection_uses_rectangle_labels(self) -> None:
        config = build_label_config("object-detection", ["car", "person"])
        root = ElementTree.fromstring(config)
        control = root.find("RectangleLabels")
        assert control is not None
        assert [child.get("value") for child in control] == ["car", "person"]

    def test_segmentation_uses_polygon_labels(self) -> None:
        config = build_label_config("image-segmentation", ["road"])
        assert ElementTree.fromstring(config).find("PolygonLabels") is not None

    def test_image_value_matches_what_push_tasks_writes(self) -> None:
        # Provision writes Task.data = {"image": url}. If these names diverge,
        # Label Studio renders an empty task without reporting the mismatch.
        image = ElementTree.fromstring(build_label_config("object-detection")).find("Image")
        assert image is not None
        assert image.get("value") == "$image"

    def test_falls_back_to_default_label_when_none_given(self) -> None:
        config = build_label_config("object-detection", [])
        control = ElementTree.fromstring(config).find("RectangleLabels")
        assert control is not None
        assert [child.get("value") for child in control] == list(DEFAULT_LABELS)

    def test_deduplicates_and_trims_preserving_order(self) -> None:
        config = build_label_config("object-detection", [" car ", "person", "car", "  "])
        control = ElementTree.fromstring(config).find("RectangleLabels")
        assert control is not None
        assert [child.get("value") for child in control] == ["car", "person"]

    def test_escapes_quotes_in_label_names(self) -> None:
        # Nhãn do người dùng đặt — dấu nháy lọt thẳng vào XML sẽ tạo ra
        # label_config hỏng, và Label Studio từ chối cả project.
        config = build_label_config("object-detection", ['biển "STOP"'])
        control = ElementTree.fromstring(config).find("RectangleLabels")
        assert control is not None
        assert [child.get("value") for child in control] == ['biển "STOP"']

    def test_classification_is_rejected_with_reason(self) -> None:
        # Đo thật trên deployment này: project cấu hình <Choices>, gán nhãn
        # xong, export COCO trả images: [] và annotations: [] — nhãn không có
        # đường nào đi về Hub. Từ chối ở đây thay vì để phát hiện lúc sync.
        with pytest.raises(UnsupportedTaskError, match="COCO"):
            build_label_config("image-classification", ["cat", "dog"])
        assert "image-classification" not in supported_tasks()

    def test_every_supported_task_produces_parsable_xml(self) -> None:
        for task in supported_tasks():
            ElementTree.fromstring(build_label_config(task, ["a", "b"]))

    def test_each_label_gets_a_colour(self) -> None:
        config = build_label_config("object-detection", ["a", "b", "c"])
        colours = re.findall(r'background="(#[0-9A-F]{6})"', config)
        assert len(colours) == 3


class TestCategoriesFromCoco:
    def test_reads_category_names(self) -> None:
        document = {"categories": [{"id": 0, "name": "car"}, {"id": 1, "name": "person"}]}
        assert categories_from_coco(document) == ["car", "person"]

    def test_returns_empty_on_unexpected_shape(self) -> None:
        # Gợi ý nhãn hỏng chỉ nên rơi về mặc định, không phải làm hỏng cả việc
        # mở project.
        assert categories_from_coco(None) == []
        assert categories_from_coco({"categories": "nope"}) == []
        assert categories_from_coco({"categories": [{"id": 0}]}) == []
