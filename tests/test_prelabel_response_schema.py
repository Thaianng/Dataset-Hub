"""PrelabelResponseSchema: đổi tên field/path trong response JSON của provider
prelabel mà không sửa code — xem storage_api/prelabel_coco.py và
settings.py::load_prelabel_schema (đọc PRELABEL_RESPONSE_* từ env).

Khác test_prelabel_coco_parity.py: file đó so khớp với chính implementation
gốc của IDP-Prelabel-Pipeline (dependency ngoài). File này chỉ kiểm adapter
tự thân — provider giả định với hình dạng JSON khác IDP.
"""

from __future__ import annotations

from storage_api.prelabel_coco import (
    DEFAULT_PRELABEL_SCHEMA,
    PrelabelResponseSchema,
    boxes_from_idp_result,
)


def test_default_schema_reads_idp_shaped_envelope() -> None:
    envelope = {
        "pages": {
            "0": {
                "image_size": {"width": 100, "height": 100},
                "bbox_format": "xyxy_normalized_1000",
                "chunks": [
                    {"id": "c1", "label": "Paragraph", "content": "hello", "bbox": [0, 0, 500, 500]}
                ],
                "tables": {"tables": []},
                "objects": [],
            }
        }
    }
    boxes = boxes_from_idp_result(envelope)
    assert [box["label"] for box in boxes] == ["Paragraph"]
    assert boxes[0]["content"] == "hello"


def test_custom_schema_reads_differently_shaped_envelope() -> None:
    """Provider giả định: page ở "result.page", box ở "blocks" (không phải
    "chunks"/"tables"/"objects"), field tên khác (category/box/text)."""
    schema = PrelabelResponseSchema(
        page_path="result.page",
        chunks_field="blocks",
        tables_field="",
        objects_field="",
        label_field="category",
        bbox_field="box",
        content_field="text",
    )
    envelope = {
        "result": {
            "page": {
                "image_size": {"width": 100, "height": 100},
                "bbox_format": "xyxy_normalized_1000",
                "blocks": [
                    {"id": "b1", "category": "Title", "text": "hi", "box": [10, 10, 200, 200]}
                ],
            }
        }
    }
    boxes = boxes_from_idp_result(envelope, schema)
    assert [box["label"] for box in boxes] == ["Title"]
    assert boxes[0]["content"] == "hi"
    assert boxes[0]["bbox"] == [10, 10, 200, 200]


def test_missing_configured_path_yields_no_boxes_not_a_crash() -> None:
    schema = PrelabelResponseSchema(page_path="does.not.exist")
    assert boxes_from_idp_result({"pages": {"0": {}}}, schema) == []


def test_default_schema_constant_is_the_default_argument() -> None:
    # Gọi boxes_from_idp_result(envelope) không kèm schema phải luôn tương
    # đương DEFAULT_PRELABEL_SCHEMA — đổi giá trị mặc định của tham số này
    # sau này phải làm assert dưới đây đỏ, chặn drift âm thầm.
    assert boxes_from_idp_result.__defaults__ == (DEFAULT_PRELABEL_SCHEMA,)
