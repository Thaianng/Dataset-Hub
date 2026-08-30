"""Unit test cho storage_api/labelstudio_bridge.py::rewrite_coco_file_names.

Dữ liệu trong REAL_COCO_EXPORT_JSON là nguyên văn response thật đo được khi
test tay COCO export trên instance Label Studio ngoài (project tạm, đã xoá) —
không phải suy đoán về format.
"""

from __future__ import annotations

import json

import pytest

from storage_api.labelstudio_bridge import (
    LABELSTUDIO_TITLE_MAX_CHARS,
    CocoRewriteError,
    rewrite_coco_file_names,
    shard_title,
)

# Hình dạng file_name (images/<8-hex>__<basename gốc>) đo được thật trên
# instance ngoài. Ở đây basename = content_sha256 giả lập (64 hex) — đúng
# convention push_tasks() bắt buộc — cộng 1 entry KHÔNG khớp convention đó
# (mô phỏng task tạo thủ công ngoài luồng push_tasks) để phủ nhánh bỏ qua.
CONTENT_SHA256_A = "a" * 64
CONTENT_SHA256_B = "b" * 64
REAL_COCO_EXPORT_JSON = {
    "images": [
        {"width": 300, "height": 400, "id": 0, "file_name": f"images/9df97fa5__{CONTENT_SHA256_A}"},
        {"width": 300, "height": 400, "id": 1, "file_name": f"images/433be7bd__{CONTENT_SHA256_B}"},
    ],
    "categories": [{"id": 0, "name": "cat"}],
    "annotations": [
        {
            "id": 0,
            "image_id": 0,
            "category_id": 0,
            "segmentation": [],
            "bbox": [30.0, 40.0, 60.0, 80.0],
            "ignore": 0,
            "iscrowd": 0,
            "area": 4800.0,
        }
    ],
    "info": {
        "year": 2026,
        "version": "1.0",
        "description": "",
        "contributor": "Label Studio",
        "url": "",
        "date_created": "2026-08-28 11:07:50.576203",
    },
}


def test_rewrites_file_names_to_bare_content_hash() -> None:
    rewritten_bytes, content_names = rewrite_coco_file_names(
        json.dumps(REAL_COCO_EXPORT_JSON).encode("utf-8")
    )
    document = json.loads(rewritten_bytes)
    file_names = [entry["file_name"] for entry in document["images"]]
    assert file_names == [CONTENT_SHA256_A, CONTENT_SHA256_B]
    assert content_names == [CONTENT_SHA256_A, CONTENT_SHA256_B]


def test_drops_info_block_not_understood_by_coco_merge() -> None:
    rewritten_bytes, _ = rewrite_coco_file_names(json.dumps(REAL_COCO_EXPORT_JSON).encode("utf-8"))
    document = json.loads(rewritten_bytes)
    assert set(document.keys()) == {"images", "annotations", "categories"}


def test_keeps_annotations_for_kept_images_only() -> None:
    rewritten_bytes, _ = rewrite_coco_file_names(json.dumps(REAL_COCO_EXPORT_JSON).encode("utf-8"))
    document = json.loads(rewritten_bytes)
    assert len(document["annotations"]) == 1
    assert document["annotations"][0]["image_id"] == 0


def test_skips_images_not_matching_push_tasks_naming() -> None:
    manual_task_doc = {
        "images": [{"id": 0, "file_name": "some/manual/path.jpg"}],
        "annotations": [{"id": 0, "image_id": 0, "category_id": 0, "bbox": [0, 0, 1, 1]}],
        "categories": [],
    }
    rewritten_bytes, content_names = rewrite_coco_file_names(json.dumps(manual_task_doc).encode("utf-8"))
    document = json.loads(rewritten_bytes)
    assert document["images"] == []
    assert document["annotations"] == []
    assert content_names == []


def test_raises_on_invalid_json() -> None:
    with pytest.raises(CocoRewriteError):
        rewrite_coco_file_names(b"not json")


def test_raises_on_missing_images_array() -> None:
    with pytest.raises(CocoRewriteError):
        rewrite_coco_file_names(json.dumps({"annotations": []}).encode("utf-8"))


def test_raises_on_non_object_root() -> None:
    with pytest.raises(CocoRewriteError):
        rewrite_coco_file_names(json.dumps([1, 2, 3]).encode("utf-8"))


# ── Điền kích thước và lọc ảnh đã bị gỡ khỏi bộ ─────────────────────────────
# Hình dạng đo được thật: khi annotator xoá hết box rồi Submit, Label Studio
# lưu annotation `result: []` và ảnh đó VẪN nằm trong COCO export — nhưng với
# width/height = null, vì Label Studio suy kích thước từ chính kết quả gán
# nhãn. Đã xác nhận bằng export thật trên deployment này.
EXPORT_WITH_NULL_DIMENSIONS = {
    "images": [
        {"width": 640, "height": 480, "id": 0, "file_name": f"images/71b22cbd__{CONTENT_SHA256_A}"},
        {"width": None, "height": None, "id": 1, "file_name": f"images/c978f6f2__{CONTENT_SHA256_B}"},
    ],
    "categories": [{"id": 0, "name": "car"}],
    "annotations": [
        {"id": 0, "image_id": 0, "category_id": 0, "bbox": [64.0, 96.0, 192.0, 192.0]}
    ],
}


def test_fills_missing_dimensions_from_dataset() -> None:
    rewritten_bytes, _ = rewrite_coco_file_names(
        json.dumps(EXPORT_WITH_NULL_DIMENSIONS).encode("utf-8"),
        dimensions={CONTENT_SHA256_B: (1024, 768)},
    )
    by_name = {entry["file_name"]: entry for entry in json.loads(rewritten_bytes)["images"]}
    assert (by_name[CONTENT_SHA256_B]["width"], by_name[CONTENT_SHA256_B]["height"]) == (1024, 768)


def test_does_not_overwrite_dimensions_label_studio_already_reported() -> None:
    rewritten_bytes, _ = rewrite_coco_file_names(
        json.dumps(EXPORT_WITH_NULL_DIMENSIONS).encode("utf-8"),
        dimensions={CONTENT_SHA256_A: (1, 1), CONTENT_SHA256_B: (1024, 768)},
    )
    by_name = {entry["file_name"]: entry for entry in json.loads(rewritten_bytes)["images"]}
    assert (by_name[CONTENT_SHA256_A]["width"], by_name[CONTENT_SHA256_A]["height"]) == (640, 480)


def test_keep_only_drops_images_no_longer_in_the_dataset() -> None:
    # Ảnh bị gỡ khỏi bộ sau khi đã đẩy sang Label Studio vẫn nằm nguyên trong
    # export bên đó. Không lọc thì commit_annotation() từ chối CẢ file vì một
    # asset không còn là thành viên sống — một ảnh bị gỡ làm hỏng mọi lượt sync
    # sau của cả phần.
    rewritten_bytes, content_names = rewrite_coco_file_names(
        json.dumps(REAL_COCO_EXPORT_JSON).encode("utf-8"),
        keep_only={CONTENT_SHA256_A},
    )
    document = json.loads(rewritten_bytes)
    assert content_names == [CONTENT_SHA256_A]
    assert [entry["file_name"] for entry in document["images"]] == [CONTENT_SHA256_A]


def test_keep_only_also_drops_annotations_of_removed_images() -> None:
    rewritten_bytes, _ = rewrite_coco_file_names(
        json.dumps(REAL_COCO_EXPORT_JSON).encode("utf-8"),
        keep_only={CONTENT_SHA256_B},
    )
    # annotation duy nhất thuộc ảnh A, đã bị loại cùng với ảnh đó.
    assert json.loads(rewritten_bytes)["annotations"] == []


def test_content_names_are_deduplicated() -> None:
    duplicated = {
        "images": [
            {"id": 0, "width": 1, "height": 1, "file_name": f"images/aaaaaaaa__{CONTENT_SHA256_A}"},
            {"id": 1, "width": 1, "height": 1, "file_name": f"images/bbbbbbbb__{CONTENT_SHA256_A}"},
        ],
        "annotations": [],
        "categories": [],
    }
    _, content_names = rewrite_coco_file_names(json.dumps(duplicated).encode("utf-8"))
    assert content_names == [CONTENT_SHA256_A]


# ── Tiêu đề project ────────────────────────────────────────────────────────
def test_shard_title_never_exceeds_label_studio_limit() -> None:
    # Đã gặp thật: POST /api/projects/ trả 400 với tiêu đề 52 ký tự
    # ({"title": ["Ensure this field has no more than 50 characters."]}).
    for slug in ["a", "vtsai/road-signs", "e2e/labelstudio-666cda88", "x" * 200]:
        for task in ["object-detection", "zero-shot-object-detection"]:
            for index in (0, 9, 999):
                assert len(shard_title(slug, task, index)) <= LABELSTUDIO_TITLE_MAX_CHARS


def test_shard_title_keeps_the_part_number_when_it_has_to_trim() -> None:
    # Cắt slug chứ không cắt đuôi: "phần mấy" là thứ phân biệt các project của
    # cùng một bộ trong danh sách Label Studio.
    title = shard_title("x" * 200, "object-detection", 4)
    assert title.endswith("phần 5")
    assert "…" in title


def test_shard_title_drops_task_when_it_leaves_no_room_for_the_slug() -> None:
    title = shard_title("vtsai/road-signs", "t" * 60, 0)
    assert title.endswith("phần 1")
    assert "vtsai" in title
