"""storage_api/prelabel_coco.py vendor lại logic gộp box của
IDP-Prelabel-Pipeline/app/pipeline/result_format.py (dedupe Image-đè-Table,
suy reading_order, thứ tự đọc) vì 2 repo không import cross-repo ở runtime.

Test này KHÔNG thay thế test riêng của từng bên (test_result_format.py bên
IDP, hoặc test cho prelabel_coco). Mục đích duy nhất: chạy cùng 1 envelope
input qua cả 2 implementation và assert bbox/label/content khớp nhau, để một
thay đổi vô tình làm 2 bên lệch nhau bị bắt ngay ở CI thay vì lộ ra âm thầm
trong annotation set thật. Khi sửa 1 bên mà test này đỏ: hoặc đồng bộ vendor
copy trong prelabel_coco.py, hoặc nếu lệch có chủ đích thì cập nhật test để
ghi lại rõ điểm khác biệt.
"""

from __future__ import annotations

from typing import Any

from app.pipeline.result_format import build_result_format
from storage_api import prelabel_coco


def _public_fields(box: dict[str, Any]) -> dict[str, Any]:
    return {"bbox": box["bbox"], "label": box["label"], "content": box["content"]}


def _assert_parity(envelope: dict[str, Any]) -> list[dict[str, Any]]:
    reference_boxes = build_result_format(envelope)["pages"]["0"]["boxes"]
    vendored_boxes = prelabel_coco.boxes_from_idp_result(envelope)

    assert [_public_fields(box) for box in vendored_boxes] == [
        _public_fields(box) for box in reference_boxes
    ]
    return vendored_boxes


def test_parity_flattens_chunks_tables_objects_in_reading_order() -> None:
    envelope = {
        "pages": {
            "0": {
                "page_index": 0,
                "source_file": "page_0001.png",
                "image_size": {"width": 800, "height": 1000},
                "bbox_format": "xyxy_pixels",
                "chunks": [
                    {
                        "id": "chunk-1",
                        "label": "Header",
                        "content": "A",
                        "bbox": [10, 10, 100, 40],
                        "page": 0,
                        "reading_order": 0,
                    }
                ],
                "tables": {
                    "tables": [{"id": "table-1", "bbox": [10, 100, 500, 300], "content": ""}],
                    "cells": [
                        {"id": "cell-1", "table_id": "table-1", "bbox": [10, 100, 120, 150], "content": "B"}
                    ],
                },
                "objects": [
                    {
                        "id": "object-1",
                        "label": "Barcode",
                        "content": "",
                        "bbox": [600, 20, 700, 80],
                        "page": 0,
                        "score": 0.9,
                    }
                ],
            }
        }
    }

    boxes = _assert_parity(envelope)
    assert [box["bbox"] for box in boxes] == [
        [12, 10, 125, 40],
        [750, 20, 875, 80],
        [12, 100, 625, 300],
    ]


def test_parity_suppresses_table_like_image_duplicate() -> None:
    envelope = {
        "pages": {
            "0": {
                "page_index": 0,
                "source_file": "page_0001.png",
                "image_size": {"width": 800, "height": 1000},
                "bbox_format": "xyxy_pixels",
                "chunks": [
                    {
                        "id": "chunk-table",
                        "label": "Paragraph",
                        "content": "<::\n| A | B |\n|---|---|\n| | |\n: table::>",
                        "bbox": [10, 100, 500, 300],
                    }
                ],
                "tables": {"tables": [], "cells": []},
                "objects": [
                    {
                        "id": "object-table",
                        "label": "Image",
                        "content": "",
                        "bbox": [10, 100, 500, 300],
                        "source_id": "chunk-table",
                    },
                    {
                        "id": "object-map",
                        "label": "Image",
                        "content": "",
                        "bbox": [520, 100, 760, 300],
                        "source_id": "map",
                    },
                ],
            }
        }
    }

    boxes = _assert_parity(envelope)
    image_boxes = [box for box in boxes if box["label"] == "Image"]
    assert len(image_boxes) == 1
    assert image_boxes[0]["bbox"] == [650, 100, 950, 300]


def test_parity_keeps_diagram_image_with_figure_description() -> None:
    envelope = {
        "pages": {
            "0": {
                "page_index": 0,
                "source_file": "page_0001.png",
                "image_size": {"width": 2200, "height": 1700},
                "bbox_format": "xyxy_pixels",
                "chunks": [
                    {
                        "id": "diagram-chunk",
                        "label": "Paragraph",
                        "content": "Tòa nhà CT7B\n<::Floor plan diagram:\nNorth indicator 'B'.::>",
                        "bbox": [1446, 235, 1994, 849],
                    }
                ],
                "tables": {"tables": [], "cells": []},
                "objects": [
                    {
                        "id": "object-diagram",
                        "label": "Image",
                        "content": "",
                        "bbox": [1446, 235, 1994, 849],
                        "source_id": "diagram-chunk",
                    }
                ],
            }
        }
    }

    boxes = _assert_parity(envelope)
    image_boxes = [box for box in boxes if box["label"] == "Image"]
    assert len(image_boxes) == 1


def test_parity_infers_reading_order_for_boxes_without_one() -> None:
    envelope = {
        "pages": {
            "0": {
                "page_index": 0,
                "source_file": "page_0001.png",
                "image_size": {"width": 800, "height": 1000},
                "bbox_format": "xyxy_pixels",
                "chunks": [
                    {
                        "id": "chunk-1",
                        "label": "Paragraph",
                        "content": "top",
                        "bbox": [10, 10, 100, 40],
                        "reading_order": 0,
                    },
                    {
                        "id": "chunk-2",
                        "label": "Paragraph",
                        "content": "bottom",
                        "bbox": [10, 400, 100, 440],
                        "reading_order": 1,
                    },
                ],
                "tables": {"tables": [], "cells": []},
                "objects": [
                    {
                        "id": "object-no-order",
                        "label": "Stamp",
                        "content": "",
                        "bbox": [200, 200, 260, 260],
                    }
                ],
            }
        }
    }

    _assert_parity(envelope)
