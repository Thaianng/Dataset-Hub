"""Đọc lại nội dung một dataset version ĐÃ FREEZE, từ đúng nơi đã ghi lúc đó.

Tách khỏi versioning.py (lo GHI version — hot path freeze, ít đổi) và
manifest.py (lo BUILD artifact). Module này lo ĐỌC LẠI, sẽ sửa nhiều lần khi
làm UI (phân trang, filter, so sánh) — tách ra để không rủi ro đụng logic
freeze khi sửa code phục vụ UI.

QUY TẮC BẮT BUỘC: không bao giờ dùng database.stream_members()/
_member_statement() để "xem lại" một version cũ. Hai hàm đó tính "annotation
set active" theo TRẠNG THÁI SỐNG hiện tại của annotation_sets — đúng tại thời
điểm freeze, nhưng SAI nếu gọi lại sau đó (ai đó đã relabel thì "active" bây
giờ khác với lúc freeze, dù selector+watermark giống hệt). Version đã freeze
là bất biến — nguồn chân lý duy nhất là partition Iceberg + manifest.json đã
ghi lúc đó.
"""

import json

import pyarrow as pa
import pyarrow.compute as pc

from storage_api.s3 import S3Connector, split_uri

MAX_MANIFEST_BYTES = 10 * 1024 * 1024  # manifest.json luôn nhỏ (vài trăm KB)


def read_manifest(s3: S3Connector, manifest_uri: str) -> dict[str, object]:
    key = split_uri(manifest_uri, s3.bucket)
    content = s3.read_object(s3.bucket, key, MAX_MANIFEST_BYTES, "MAX_MANIFEST_BYTES")
    return json.loads(content)


def annotation_set_ids_for_split(table: pa.Table, split: str | None) -> set[str]:
    split_table = table if split is None else table.filter(pc.equal(table.column("split"), split))
    flattened = pc.list_flatten(split_table.column("annotation_set_ids"))
    return {str(value) for value in pc.unique(flattened).to_pylist() if value is not None}


def annotation_member_count_for_split(
    table: pa.Table,
    split: str | None,
    annotation_set_ids: set[str],
) -> int:
    split_table = table if split is None else table.filter(pc.equal(table.column("split"), split))
    member_sets = split_table.column("annotation_set_ids").to_pylist()
    return sum(
        1
        for member_annotation_ids in member_sets
        if not annotation_set_ids.isdisjoint(member_annotation_ids)
    )


def effective_annotation_set_ids(snapshot: dict[str, object]) -> set[str]:
    effective_ids: set[str] = set()
    latest_prelabel: dict[tuple[str, str], tuple[str, str]] = {}
    for annotation_set_id, raw_entry in snapshot.items():
        if not isinstance(raw_entry, dict):
            continue
        source_system = raw_entry.get("source_system")
        original_name = raw_entry.get("original_name")
        is_prelabel = source_system == "idp-prelabel" or (
            source_system is None
            and isinstance(original_name, str)
            and original_name.startswith("prelabel-")
        )
        if not is_prelabel:
            effective_ids.add(annotation_set_id)
            continue
        task = raw_entry.get("task")
        annotation_format = raw_entry.get("annotation_format")
        created_at = raw_entry.get("created_at")
        if not isinstance(task, str) or not isinstance(annotation_format, str):
            continue
        sort_key = created_at if isinstance(created_at, str) else ""
        group_key = (task, annotation_format)
        previous = latest_prelabel.get(group_key)
        if previous is None or (sort_key, annotation_set_id) > previous:
            latest_prelabel[group_key] = (sort_key, annotation_set_id)
    effective_ids.update(annotation_set_id for _, annotation_set_id in latest_prelabel.values())
    return effective_ids


def version_annotation_stats(
    table: pa.Table,
    effective_ids: set[str],
) -> tuple[int, int]:
    member_annotation_ids = table.column("annotation_set_ids").to_pylist()
    annotation_set_ids: set[str] = set()
    labeled_member_count = 0
    for member_ids in member_annotation_ids:
        member_effective_ids = effective_ids.intersection(str(value) for value in member_ids)
        if not member_effective_ids:
            continue
        labeled_member_count += 1
        annotation_set_ids.update(member_effective_ids)
    return labeled_member_count, len(annotation_set_ids)
