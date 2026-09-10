"""Convert COCO export của Label Studio sang định dạng build_hub chấp nhận.

Tách khỏi routers/labelstudio_bridge.py (FastAPI) để test được bằng dữ liệu
JSON thuần, không cần mock HTTP/DB — theo đúng lý do annotation_match.py và
coco_merge.py cũng đứng riêng khỏi routers/annotations.py.

Vấn đề cần giải: Label Studio tự sinh `file_name` = `images/<8-hex>__<basename
URL gốc>` trong COCO export (đã xác nhận bằng test thật, xem
labelstudio_client.py). Nếu basename đó = content_sha256 (bắt buộc lúc push
task, xem push_tasks() trong labelstudio_bridge router), hàm dưới đây rewrite
lại `file_name` về đúng content_sha256 trần — để commit_annotation() nhận
`assets` là content_sha256 trực tiếp, không cần resolve_asset_references()
theo tên như luồng upload thủ công thông thường.
"""

from __future__ import annotations

import json
from typing import Any

from storage_api.labelstudio_client import extract_content_sha256_from_coco_file_name

# Label Studio giới hạn `title` của project ở 50 ký tự (Django max_length) —
# đã gặp thật: POST /api/projects/ trả 400
# {"title": ["Ensure this field has no more than 50 characters."]} với tiêu đề
# 52 ký tự. Không phải con số tự đặt cho đẹp.
LABELSTUDIO_TITLE_MAX_CHARS = 50


def shard_title(slug: str, task: str, shard_index: int) -> str:
    """Tiêu đề project cho một phần: annotator nhìn danh sách project là biết
    ngay bộ nào/phần nào, không phải tra id.

    Cắt phần SLUG chứ không cắt đuôi: "phần mấy" là thứ phân biệt các project
    của cùng một bộ, mất nó thì cả danh sách trông giống hệt nhau.
    """
    suffix = f" · {task} · phần {shard_index + 1}"
    room = LABELSTUDIO_TITLE_MAX_CHARS - len(suffix)
    if room < 8:
        # Tên task dài tới mức không còn chỗ cho slug — bỏ task khỏi tiêu đề,
        # nó vẫn nằm trong cột `task` của labelstudio_projects.
        suffix = f" · phần {shard_index + 1}"
        room = LABELSTUDIO_TITLE_MAX_CHARS - len(suffix)
    head = slug if len(slug) <= room else slug[: max(room - 1, 0)] + "…"
    return (head + suffix)[:LABELSTUDIO_TITLE_MAX_CHARS]


class CocoRewriteError(ValueError):
    """COCO export không đọc được, hoặc có image entry không map được về content_sha256."""


def rewrite_coco_file_names(
    coco_bytes: bytes,
    dimensions: dict[str, tuple[int, int]] | None = None,
    keep_only: set[str] | None = None,
) -> tuple[bytes, list[str]]:
    """Trả (JSON đã rewrite, danh sách content_sha256 đã dùng, không trùng).

    Bỏ qua (không raise) các `images` entry không khớp mẫu
    `images/<8-hex>__...` — nghĩa là task được tạo thủ công ngoài luồng
    push_tasks() (vd test tay qua UI). Annotation của những ảnh đó vẫn nằm
    trong `annotations` nhưng sẽ không map được asset nào — coi là dữ liệu
    không hợp lệ để commit, tầng gọi (endpoint sync) tự quyết định raise nếu
    muốn nghiêm ngặt hơn.

    `dimensions` (content_sha256 hex -> (width, height)): điền lại `width`/
    `height` khi Label Studio để null. Xảy ra thật với annotation `result: []`
    (annotator xoá hết box rồi Submit) — Label Studio suy kích thước từ chính
    kết quả gán nhãn, không có kết quả thì không có kích thước. build_hub đã
    đo sẵn lúc ingest nên điền được, thay vì lưu vĩnh viễn một file COCO có
    null ở CAS.

    `keep_only`: chỉ giữ ảnh thuộc tập này. Tầng gọi truyền danh sách ảnh CÒN
    LÀ THÀNH VIÊN SỐNG của bộ — ảnh bị gỡ khỏi dataset sau khi đã đẩy sang
    Label Studio vẫn nằm trong export bên đó, mà commit_annotation() từ chối
    nhãn trỏ tới ảnh không còn là thành viên (validate_asset_references) nên
    cả lượt sync sẽ hỏng vì một ảnh đã bị gỡ.
    """
    try:
        document = json.loads(coco_bytes)
    except json.JSONDecodeError as error:
        raise CocoRewriteError(f"COCO export không phải JSON hợp lệ: {error}") from error
    if not isinstance(document, dict):
        raise CocoRewriteError("COCO export phải là JSON object ở gốc")
    images = document.get("images")
    if not isinstance(images, list):
        raise CocoRewriteError("COCO export thiếu mảng `images`")

    kept_image_ids: set[Any] = set()
    rewritten_images: list[dict[str, Any]] = []
    content_names: list[str] = []
    seen: set[str] = set()
    for entry in images:
        if not isinstance(entry, dict):
            continue
        file_name = entry.get("file_name")
        if not isinstance(file_name, str):
            continue
        content_name = extract_content_sha256_from_coco_file_name(file_name)
        if content_name is None:
            continue
        if keep_only is not None and content_name not in keep_only:
            continue
        rewritten_entry = dict(entry)
        rewritten_entry["file_name"] = content_name
        size = (dimensions or {}).get(content_name)
        if size is not None:
            if not isinstance(rewritten_entry.get("width"), int):
                rewritten_entry["width"] = size[0]
            if not isinstance(rewritten_entry.get("height"), int):
                rewritten_entry["height"] = size[1]
        rewritten_images.append(rewritten_entry)
        # Không trùng: `assets` của annotation set là tập ảnh được gắn nhãn,
        # lặp cùng một hash chỉ làm phình annotation_set_assets.
        if content_name not in seen:
            seen.add(content_name)
            content_names.append(content_name)
        kept_image_ids.add(entry.get("id"))

    annotations = document.get("annotations")
    rewritten_annotations = (
        [
            entry
            for entry in annotations
            if isinstance(entry, dict) and entry.get("image_id") in kept_image_ids
        ]
        if isinstance(annotations, list)
        else []
    )

    rewritten_document = {
        "images": rewritten_images,
        "annotations": rewritten_annotations,
        "categories": document.get("categories", []),
    }
    return json.dumps(rewritten_document, indent=2, sort_keys=True).encode("utf-8"), content_names
