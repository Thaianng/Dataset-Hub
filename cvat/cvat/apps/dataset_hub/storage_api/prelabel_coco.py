"""Gộp kết quả pipeline prelabel (nhiều ảnh) thành 1 file COCO.

IDP-Prelabel-Pipeline là 1 service độc lập (repo con IDP-Prelabel-Pipeline/),
không phải dependency của storage_api. `_collect_boxes` bên dưới GIỮ NGUYÊN
logic của IDP-Prelabel-Pipeline/app/pipeline/result_format.py (gộp
chunks+tables+objects, khử trùng lặp box "Image" đè lên bảng/text đã OCR, suy
`reading_order` cho box không có sẵn bằng nội suy trục y) — copy trực tiếp vì
2 repo sống độc lập, không import cross-repo. Khác bản gốc duy nhất ở
`_public_box`: bản gốc chỉ giữ {bbox,label,content}, ở đây giữ thêm
`reading_order` vì COCO attributes cần nó.

`PrelabelResponseSchema` là tầng adapter phía TRƯỚC `_collect_boxes`: đọc
path/tên field từ JSON thô của provider (cấu hình qua PRELABEL_* trong
settings.py) rồi map về đúng khung {id,label,bbox,content,...} mà
`_format_box`/`_collect_boxes` đã hiểu. Đổi provider (schema JSON khác) chỉ
cần đổi env, không sửa `_collect_boxes` — logic dedup/reading-order chỉ có ý
nghĩa với box đã ở dạng chuẩn nên KHÔNG tham số hoá phần đó.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Đúng thứ tự 11 nhãn DLA Planning v3.1, xác nhận tại
# IDP-Prelabel-Pipeline/app/pipeline/label_studio_format.py.
DLA_CATEGORIES = [
    "Title",
    "Section Header",
    "Header",
    "Footer",
    "Paragraph",
    "Table",
    "Barcode",
    "QR Code",
    "Signature",
    "Stamp",
    "Image",
]
LABEL_TO_CATEGORY_ID = {name: index + 1 for index, name in enumerate(DLA_CATEGORIES)}

BBOX_FORMAT_NORMALIZED = "xyxy_normalized_1000"
NORMALIZED_SCALE = 1000


@dataclass(frozen=True)
class PrelabelResponseSchema:
    """Hình dạng JSON của 1 provider prelabel — nơi DUY NHẤT cần đổi khi thay
    model/provider khác IDP mặc định, miễn provider đó vẫn trả về 1 "page"
    gồm chunk/table/object có bbox+label như DLA (schema khác hẳn thì cần
    adapter riêng, không phải chỉnh field ở đây).

    `page_path`/`*_field`: dot-path bên trong response JSON, dùng bởi
    `_read_path()`. Rỗng ("") nghĩa là chính envelope/item đó, không đi xuống
    thêm — cho phép trỏ thẳng tới field ở gốc.
    """

    # Đường tới object "page" trong envelope JSON. Mặc định của IDP: 1 ảnh
    # gửi riêng lẻ luôn trả về đúng 1 page ở khoá "0" — xem
    # boxes_from_idp_result() ở caller cũ trước khi có schema này.
    page_path: str = "pages.0"
    chunks_field: str = "chunks"
    tables_field: str = "tables.tables"
    objects_field: str = "objects"
    # Field bên trong MỖI item (chunk/table/object) sau khi đã lấy được mảng
    # ở trên — đổi tên nếu provider dùng khoá khác (vd "text" thay vì
    # "content", "box" thay vì "bbox").
    id_field: str = "id"
    label_field: str = "label"
    bbox_field: str = "bbox"
    content_field: str = "content"
    content_html_field: str = "content_html"
    reading_order_field: str = "reading_order"
    score_field: str = "score"


DEFAULT_PRELABEL_SCHEMA = PrelabelResponseSchema()


def coco_categories() -> list[dict[str, Any]]:
    return [
        {"id": category_id, "name": name, "supercategory": "layout"}
        for name, category_id in LABEL_TO_CATEGORY_ID.items()
    ]


def _read_path(source: Any, path: str) -> Any:
    """dot-path đơn giản trên dict lồng nhau — "" trả nguyên `source`,
    "tables.tables" -> source["tables"]["tables"]. Thiếu 1 mắt xích hoặc gặp
    kiểu không phải dict giữa đường -> None, KHÔNG raise: field lạ chỉ nên
    làm mất mảng box đó, không được làm chết cả request prelabel."""
    if not path:
        return source
    value: Any = source
    for key in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def boxes_from_idp_result(
    envelope: dict[str, Any], schema: PrelabelResponseSchema = DEFAULT_PRELABEL_SCHEMA
) -> list[dict[str, Any]]:
    """1 ảnh (luôn 1 page vì mỗi ảnh gửi riêng lẻ tới provider) -> list box đã
    gộp chunk+table+object, dedup, có bbox normalized 0..1000 (xyxy) và
    reading_order (nếu suy được).

    `schema` mặc định khớp đúng response của IDP-Prelabel-Pipeline hiện tại;
    đổi provider khác thì truyền schema khác (xem settings.py::prelabel_schema,
    dựng từ PRELABEL_RESPONSE_* trong .env) — không cần sửa hàm này."""
    page = _read_path(envelope, schema.page_path)
    if not isinstance(page, dict):
        return []
    return _collect_boxes(page, schema)


def build_coco(
    images: list[tuple[str, str, int, int, list[dict[str, Any]]]],
) -> dict[str, Any]:
    """images: list[(content_sha256, original_name, width, height, boxes)].
    boxes: output của boxes_from_idp_result(), bbox normalized 0..1000 xyxy.

    images[].file_name = content_sha256 (không phải original_name) — đã xác
    nhận resolve_asset_references() (storage_api/db/assets.py) chấp nhận
    sha256 hex trực tiếp làm reference, và parse_coco() (annotation_preview.py)
    chỉ so `file_name` với set reference bất kỳ, không ràng buộc phải là tên
    file thật. Dùng sha256 tránh đụng độ trùng tên khi nhiều ảnh khác thư mục
    trùng basename.

    Nhãn không thuộc 11 category DLA -> bỏ qua box đó, không phá cả file.
    """
    coco_images: list[dict[str, Any]] = []
    coco_annotations: list[dict[str, Any]] = []
    annotation_id = 1

    for image_id, (content_sha256, _original_name, width, height, boxes) in enumerate(images, start=1):
        coco_images.append(
            {
                "id": image_id,
                "file_name": content_sha256,
                "width": width,
                "height": height,
            }
        )
        for box in boxes:
            category_id = LABEL_TO_CATEGORY_ID.get(str(box.get("label")))
            if category_id is None:
                continue
            bbox = box.get("bbox")
            if not (isinstance(bbox, list) and len(bbox) == 4):
                continue
            x1, y1, x2, y2 = (float(value) for value in bbox)
            pixel_x1 = x1 / NORMALIZED_SCALE * width
            pixel_y1 = y1 / NORMALIZED_SCALE * height
            pixel_x2 = x2 / NORMALIZED_SCALE * width
            pixel_y2 = y2 / NORMALIZED_SCALE * height
            box_width = max(0.0, pixel_x2 - pixel_x1)
            box_height = max(0.0, pixel_y2 - pixel_y1)
            coco_annotations.append(
                {
                    "id": annotation_id,
                    "image_id": image_id,
                    "category_id": category_id,
                    "bbox": [
                        round(pixel_x1, 2),
                        round(pixel_y1, 2),
                        round(box_width, 2),
                        round(box_height, 2),
                    ],
                    "area": round(box_width * box_height, 2),
                    "iscrowd": 0,
                    "attributes": {
                        "content": box.get("content") or "",
                        "reading_order": box.get("reading_order"),
                    },
                }
            )
            annotation_id += 1

    return {
        "images": coco_images,
        "annotations": coco_annotations,
        "categories": coco_categories(),
    }


# ─────────────────────────── vendored từ IDP-Prelabel-Pipeline ───────────────
# app/pipeline/result_format.py — copy nguyên logic, chỉ đổi _public_box để
# giữ reading_order (bản gốc bỏ field này vì result_format.json không cần).


def _collect_boxes(page: dict[str, Any], schema: PrelabelResponseSchema) -> list[dict[str, Any]]:
    boxes: list[dict[str, Any]] = []
    page_index = page.get("page_index")

    for chunk in _read_path(page, schema.chunks_field) or []:
        if isinstance(chunk, dict):
            boxes.append(
                _format_box(chunk, schema, page=page, source_type="chunk", default_page=page_index)
            )

    for table in _read_path(page, schema.tables_field) or []:
        if isinstance(table, dict):
            boxes.append(
                _format_box(
                    table, schema, page=page, source_type="table",
                    default_label="Table", default_page=page_index,
                )
            )

    for item in _read_path(page, schema.objects_field) or []:
        if isinstance(item, dict):
            boxes.append(
                _format_box(item, schema, page=page, source_type="object", default_page=page_index)
            )

    boxes = _suppress_text_like_images([box for box in boxes if box.get("bbox")])
    _assign_order_keys(boxes)
    boxes = sorted(
        boxes,
        key=lambda box: (box.get("page") or 0, box["_order"], box["bbox"][1], box["bbox"][0], box["label"]),
    )
    return [_public_box(box) for box in boxes]


def _assign_order_keys(boxes: list[dict[str, Any]]) -> None:
    ordered = sorted(
        (box for box in boxes if _as_number(box.get("reading_order")) is not None),
        key=lambda box: _as_number(box.get("reading_order")) or 0.0,
    )
    for box in boxes:
        order = _as_number(box.get("reading_order"))
        if order is not None:
            box["_order"] = order
            continue
        previous = [
            _as_number(item.get("reading_order")) or 0.0 for item in ordered if item["bbox"][1] <= box["bbox"][1]
        ]
        box["_order"] = (previous[-1] + 0.5) if previous else -0.5


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _format_box(
    item: dict[str, Any],
    schema: PrelabelResponseSchema,
    *,
    page: dict[str, Any],
    source_type: str,
    default_label: str | None = None,
    default_page: Any = None,
) -> dict[str, Any]:
    box = {
        "id": item.get(schema.id_field),
        "label": item.get(schema.label_field) or default_label or item.get("raw_label") or "Unknown",
        "bbox": _normalize_bbox(item.get(schema.bbox_field), page),
        "content": item.get(schema.content_field) or "",
        "page": _safe_int(default_page) if default_page is not None else item.get("page"),
        "source_type": source_type,
    }

    # content_html/reading_order/score đọc theo tên field cấu hình được;
    # phần còn lại là chi tiết nội bộ của IDP (liên kết bảng, gợi ý loại) nên
    # vẫn đọc tên cố định — provider khác không có thì đơn giản là thiếu.
    optional = {
        schema.content_html_field: "content_html",
        schema.reading_order_field: "reading_order",
        schema.score_field: "score",
    }
    for source_key, target_key in optional.items():
        if source_key and source_key in item and item.get(source_key) is not None:
            box[target_key] = item[source_key]
    for key in ("parent_id", "table_id", "raw_label", "source", "source_id", "type_hint"):
        if key in item and item.get(key) is not None:
            box[key] = item[key]

    return box


def _public_box(box: dict[str, Any]) -> dict[str, Any]:
    return {
        "bbox": box["bbox"],
        "label": box["label"],
        "content": box.get("content_html") or box.get("content") or "",
        "reading_order": box.get("_order"),
    }


def _normalize_bbox(bbox: Any, page: dict[str, Any]) -> list[int] | None:
    if not _valid_bbox(bbox):
        return None
    if page.get("bbox_format") == BBOX_FORMAT_NORMALIZED:
        return _clamp_normalized_bbox(bbox)

    size = page.get("image_size") if isinstance(page.get("image_size"), dict) else {}
    width = size.get("width")
    height = size.get("height")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        return None

    normalized = [
        round(float(bbox[0]) / width * NORMALIZED_SCALE),
        round(float(bbox[1]) / height * NORMALIZED_SCALE),
        round(float(bbox[2]) / width * NORMALIZED_SCALE),
        round(float(bbox[3]) / height * NORMALIZED_SCALE),
    ]
    return _clamp_normalized_bbox(normalized)


def _safe_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 10**9


def _valid_bbox(bbox: Any) -> bool:
    return (
        isinstance(bbox, list)
        and len(bbox) == 4
        and all(isinstance(value, (int, float)) for value in bbox)
        and bbox[2] > bbox[0]
        and bbox[3] > bbox[1]
    )


def _clamp_normalized_bbox(bbox: list[float]) -> list[int] | None:
    clamped = [min(NORMALIZED_SCALE, max(0, round(float(value)))) for value in bbox]
    if clamped[2] <= clamped[0] or clamped[3] <= clamped[1]:
        return None
    return clamped


def _suppress_text_like_images(boxes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    text_boxes = [box for box in boxes if box.get("source_type") in {"chunk", "table", "table_cell"}]
    kept: list[dict[str, Any]] = []
    for box in boxes:
        if box.get("source_type") == "object" and box.get("label") == "Image":
            if any(_is_text_like_image_duplicate(box, text_box) for text_box in text_boxes):
                continue
        kept.append(box)
    return kept


def _is_text_like_image_duplicate(image_box: dict[str, Any], text_box: dict[str, Any]) -> bool:
    content = str(text_box.get("content") or "").lower()
    if not any(token in content for token in ("<table", ": table::>", "|---")):
        return False
    same_source = image_box.get("source_id") in {text_box.get("id"), text_box.get("parent_id")}
    return same_source or _intersection_ratio(image_box["bbox"], text_box["bbox"]) >= 0.80


def _intersection_ratio(first: list[int], second: list[int]) -> float:
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[2], second[2])
    bottom = min(first[3], second[3])
    intersection = max(0, right - left) * max(0, bottom - top)
    first_area = max(0, first[2] - first[0]) * max(0, first[3] - first[1])
    return intersection / max(1, first_area)
