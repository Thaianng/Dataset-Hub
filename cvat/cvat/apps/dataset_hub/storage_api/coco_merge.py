"""Dựng lại một file COCO đã gộp khi relabel MỘT PHẦN ảnh.

Ngoại lệ có chủ đích với triết lý "giữ nguyên byte gốc" của
annotation_match.py: khi annotation set mới có `supersedes` và chỉ chứa một
phần ảnh của set cũ (COCO), coi đó là "chỉ sửa những ảnh này" chứ không phải
"xoá nhãn của mọi ảnh khác" — supersedes vốn hoạt động ở cấp CẢ FILE, nên nếu
không merge, ảnh không đổi sẽ mất nhãn hoàn toàn khỏi trạng thái sống (đã xác
nhận bằng test thật, không phải suy đoán).

Chỉ áp dụng cho annotation_format="coco" (single_file). Các định dạng
single_file khác (jsonl/csv/parquet) và mọi định dạng per_asset (yolo/
voc-xml/mask-png) KHÔNG đi qua module này — per_asset vốn đã đúng theo thiết
kế (1 file/1 ảnh, relabel 1 ảnh không đụng ảnh khác).
"""

import json
from typing import Any
from uuid import UUID

from storage_api.database import DatabaseConnector
from storage_api.errors import AnnotationValidationError


class CocoMergeError(AnnotationValidationError):
    """File cũ hoặc mới không đọc được như COCO hợp lệ, hoặc có ảnh mơ hồ."""


def _load_coco(content: bytes, label: str) -> dict[str, Any]:
    try:
        document = json.loads(content)
    except json.JSONDecodeError as error:
        raise CocoMergeError(f"file COCO {label} không phải JSON hợp lệ: {error}") from error
    if not isinstance(document, dict):
        raise CocoMergeError(f"file COCO {label} phải là JSON object ở gốc")
    if not isinstance(document.get("images"), list):
        raise CocoMergeError(f"file COCO {label} thiếu mảng `images`")
    if not isinstance(document.get("annotations"), list):
        raise CocoMergeError(f"file COCO {label} thiếu mảng `annotations`")
    return document


def _resolve_images(
    images: list[Any], database: DatabaseConnector, dataset_id: UUID, label: str
) -> dict[int, str]:
    """image_id (trong CHÍNH file này) -> content_sha256 hex.

    Dùng resolve_asset_references() đã sửa ở Phần 1 (ambiguous-aware) — nếu
    file_name khớp nhiều ảnh khác nhau, KHÔNG được âm thầm merge sai, phải
    dừng lại và báo lỗi giống hệt validate preflight.
    """
    references: set[str] = set()
    name_by_image_id: dict[int, str] = {}
    for entry in images:
        if not isinstance(entry, dict):
            continue
        image_id = entry.get("id")
        file_name = entry.get("file_name")
        if not isinstance(image_id, int) or not isinstance(file_name, str):
            continue
        references.add(file_name)
        name_by_image_id[image_id] = file_name

    resolved, ambiguous, _total = database.resolve_asset_references(dataset_id, references)
    if ambiguous:
        raise CocoMergeError(
            f"file COCO {label} tham chiếu tên ảnh khớp nhiều ảnh khác nhau trong bộ "
            f"(dùng đường dẫn đầy đủ để phân biệt): {sorted(ambiguous)[:10]!r}"
        )

    result: dict[int, str] = {}
    for image_id, file_name in name_by_image_id.items():
        digest = resolved.get(file_name)
        if digest is not None:
            result[image_id] = digest
    return result


def merge_coco(
    old_content: bytes,
    new_content: bytes,
    database: DatabaseConnector,
    dataset_id: UUID,
) -> bytes:
    """Trả về byte JSON của file COCO đã gộp.

    Ảnh có trong `new` (theo content_sha256, không theo file_name — file_name
    có thể đổi giữa hai lần nộp mà vẫn là cùng một ảnh): annotation lấy từ
    `new`. Ảnh CHỈ có trong `old` (không xuất hiện trong new.images theo nội
    dung): annotation giữ nguyên từ `old`, coi như "không đổi".
    """
    old_doc = _load_coco(old_content, "cũ")
    new_doc = _load_coco(new_content, "mới")

    old_by_id = _resolve_images(old_doc["images"], database, dataset_id, "cũ")
    new_by_id = _resolve_images(new_doc["images"], database, dataset_id, "mới")
    for document, identities in ((old_doc, old_by_id), (new_doc, new_by_id)):
        if any(annotation.get("document_scope") is not None for annotation in document["annotations"]) and len(identities) != len(set(identities.values())):
            raise CocoMergeError("Cannot merge document-scoped KIE with identical page content under different image IDs; resolve document page identities before updating this artifact")
    new_content_hashes = set(new_by_id.values())

    # image_id trong file kết quả phải không đụng độ: mỗi file COCO tự đánh
    # số riêng, "old" và "new" có thể dùng trùng dải id (0,1,2,...) cho hai
    # ảnh KHÁC NHAU — đây là chỗ dễ sai nhất. Re-index toàn bộ theo thứ tự
    # ổn định (new trước, rồi old-chỉ-cũ), ánh xạ content_sha256 -> id mới.
    next_id = 0
    content_to_new_id: dict[str, int] = {}
    merged_images: list[dict[str, Any]] = []
    merged_annotations: list[dict[str, Any]] = []

    old_images_by_id = {
        entry["id"]: entry for entry in old_doc["images"] if isinstance(entry, dict)
    }
    new_images_by_id = {
        entry["id"]: entry for entry in new_doc["images"] if isinstance(entry, dict)
    }
    old_anns_by_image_id: dict[int, list[dict[str, Any]]] = {}
    for entry in old_doc["annotations"]:
        if isinstance(entry, dict) and isinstance(entry.get("image_id"), int):
            scope = entry.get("document_scope")
            if isinstance(scope, dict):
                retained = [identifier for identifier in scope["image_ids"] if old_by_id[identifier] not in new_content_hashes]
                if not retained:
                    continue
                entry = {**entry, "image_id": retained[0], "document_scope": {**scope, "image_ids": retained}}
            old_anns_by_image_id.setdefault(entry["image_id"], []).append(entry)
    new_anns_by_image_id: dict[int, list[dict[str, Any]]] = {}
    for entry in new_doc["annotations"]:
        if isinstance(entry, dict) and isinstance(entry.get("image_id"), int):
            new_anns_by_image_id.setdefault(entry["image_id"], []).append(entry)

    # Category gộp theo TÊN, không theo id: mỗi file tự đánh số, nên "stamp" id=1 của
    # file mới không được đè "paragraph" id=1 mà ảnh không đổi của file cũ vẫn dùng.
    # Cùng tên thì giữ id cũ, định nghĩa lấy theo file mới (new thắng).
    categories_by_id: dict[Any, dict[str, Any]] = {}
    old_id_by_name: dict[Any, Any] = {}
    for entry in old_doc.get("categories", []) or []:
        if isinstance(entry, dict) and "id" in entry:
            categories_by_id[entry["id"]] = entry
            old_id_by_name.setdefault(entry.get("name"), entry["id"])
    new_category_ids: dict[Any, Any] = {}
    for entry in new_doc.get("categories", []) or []:
        if not isinstance(entry, dict) or "id" not in entry:
            continue
        target = old_id_by_name.get(entry.get("name"))
        if target is None:
            target = entry["id"]
            if target in categories_by_id:
                target = max([value for value in categories_by_id if isinstance(value, int)], default=0) + 1
        new_category_ids[entry["id"]] = target
        categories_by_id[target] = {**entry, "id": target}

    next_annotation_id = 0

    def assign_image(content_hash: str, source_entry: dict[str, Any]) -> int:
        nonlocal next_id
        if content_hash in content_to_new_id:
            return content_to_new_id[content_hash]
        assigned = next_id
        next_id += 1
        content_to_new_id[content_hash] = assigned
        merged_entry = dict(source_entry)
        merged_entry["id"] = assigned
        merged_images.append(merged_entry)
        return assigned

    scope_hashes: dict[int, list[str]] = {}

    def append_annotations(entries: list[dict[str, Any]], new_image_id: int, source_images: dict[int, str],
                           category_ids: dict[Any, Any] | None = None) -> None:
        nonlocal next_annotation_id
        for entry in entries:
            merged_entry = dict(entry)
            merged_entry["image_id"] = new_image_id
            if category_ids is not None and entry.get("category_id") in category_ids:
                merged_entry["category_id"] = category_ids[entry["category_id"]]
            merged_entry["id"] = next_annotation_id
            scope = entry.get("document_scope")
            if isinstance(scope, dict):
                scope_hashes[next_annotation_id] = [source_images[identifier] for identifier in scope["image_ids"]]
            next_annotation_id += 1
            merged_annotations.append(merged_entry)

    # Ảnh có trong "new": annotation theo new, kể cả khi ảnh đó cũng có ở old
    # (nộp lại đúng ảnh không đổi — new thắng, coi là ý định mới nhất).
    for old_image_id, content_hash in new_by_id.items():
        entry = new_images_by_id.get(old_image_id)
        if entry is None:
            continue
        new_image_id = assign_image(content_hash, entry)
        append_annotations(new_anns_by_image_id.get(old_image_id, []), new_image_id, new_by_id, new_category_ids)

    # Ảnh CHỈ có trong "old" (không đổi ở lần relabel này): giữ nguyên annotation cũ.
    for old_image_id, content_hash in old_by_id.items():
        if content_hash in new_content_hashes:
            continue
        entry = old_images_by_id.get(old_image_id)
        if entry is None:
            continue
        new_image_id = assign_image(content_hash, entry)
        append_annotations(old_anns_by_image_id.get(old_image_id, []), new_image_id, old_by_id)

    merged_annotations = [{**entry, "document_scope": {**entry["document_scope"],
        "image_ids": [content_to_new_id[digest] for digest in scope_hashes[entry["id"]]]}}
        if entry["id"] in scope_hashes else entry for entry in merged_annotations]

    merged_document = {
        "images": merged_images,
        "annotations": merged_annotations,
        "categories": list(categories_by_id.values()),
    }
    return json.dumps(merged_document, indent=2, sort_keys=True).encode("utf-8")
