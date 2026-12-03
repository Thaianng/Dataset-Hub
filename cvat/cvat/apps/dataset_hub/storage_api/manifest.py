"""Thành phần của một dataset version: bảng member (Iceberg) + manifest.json.

Hai hash, hai mục đích khác nhau — KHÔNG gộp được:

  manifest_sha256  hash của chuỗi member theo ĐÚNG   -> toàn vẹn: phát hiện dữ
                   thứ tự seq                            liệu bị sửa/thiếu dòng
  content_digest   hash của TẬP member, độc lập      -> danh tính ngữ nghĩa, đây
                   thứ tự row                            là thứ log vào MLflow

content_digest dùng bộ cộng dồn 256 bit (tổng các sha256 lá, rồi hash tổng) nên
tính được theo luồng, không cần giữ 10M hash trong RAM để sắp xếp, mà vẫn cho
cùng một giá trị bất kể thứ tự đọc.

manifest_sha256 TRƯỚC ĐÂY là hash của chính file members.parquet. Từ khi member
chuyển sang Iceberg thì không còn "một file" để hash — một version là một
partition trải trên nhiều data file, và Iceberg được phép compact/rewrite chúng
mà nội dung không đổi. Nên nó được định nghĩa lại thành hash của CHÍNH DỮ LIỆU
member theo thứ tự seq: vẫn phát hiện đúng thứ nó sinh ra để phát hiện (dữ liệu
lệch so với lúc freeze), nhưng không còn gãy khi Iceberg sắp xếp lại file bên
dưới. Vai trò "order-dependent vs order-independent" của cặp hash giữ nguyên.
"""

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pyarrow as pa
from pydantic import JsonValue

from storage_api.errors import MembersTooLargeError
from storage_api.iceberg import MAX_MEMBERS_IN_MEMORY
from storage_api.models import SplitRatio

MANIFEST_FORMAT = "dataset-hub/manifest@2"
CONTENT_DIGEST_ALGORITHM = "sha256-sum256-v1"
INTEGRITY_DIGEST_ALGORITHM = "sha256-ordered-rows-v1"
DIGEST_MODULUS = 1 << 256

MEMBER_BUILD_ARROW_SCHEMA = pa.schema(
    [
        pa.field("seq", pa.int64(), nullable=False),
        pa.field("content_sha256", pa.binary(32), nullable=False),
        pa.field("split", pa.string(), nullable=True),
        pa.field(
            "annotation_set_ids",
            pa.list_(pa.field("element", pa.string(), nullable=False)),
            nullable=False,
        ),
    ]
)


@dataclass(frozen=True)
class ManifestArtifacts:
    members_table: pa.Table
    manifest_document: bytes
    manifest_sha256: bytes
    content_digest: bytes
    member_count: int
    split_counts: dict[str, int]


KNOWN_SPLIT_NAMES = frozenset({"train", "val", "test"})


def assign_split(content_sha256: bytes, split: SplitRatio) -> str:
    """Chia split bằng hash chứ không bằng random: cùng một ảnh luôn rơi vào
    cùng split ở mọi lần chạy, và thêm ảnh mới không xáo trộn split cũ."""
    bucket = int.from_bytes(content_sha256[:8], "big") % 100
    if bucket < split.train:
        return "train"
    if bucket < split.train + split.val:
        return "val"
    return "test"


def resolve_split(
    content_sha256: bytes,
    original_split: str | None,
    split: SplitRatio,
) -> str:
    """Giữ split GỐC của nguồn khi có (vd train-*/test-* của HuggingFace
    Parquet — xem parquet_split.py::_detect_split_from_filename và
    db/db_versioning.py::_member_statement cột original_split). Giá trị gốc
    lạ (không phải train/val/test, vd "validation" chưa chuẩn hoá) không
    được ghi thẳng — schema snapshot chỉ cho phép 3 giá trị này
    để công cụ downstream (split_counts, so sánh version) không phải xử lý
    giá trị tuỳ ý.

    Không có original_split hợp lệ thì random-hash theo `split` người gọi
    khai — mọi version giờ đều đi qua POST /v1/versions, nơi người gọi tự
    khai tỷ lệ, nên chia là đúng ý định đã bày tỏ.

    Từng có cờ apply_random_fallback=False trả None thay vì chia, sinh ra
    riêng cho auto-freeze (đường tự tạo `v1` khi mọi nguồn NiFi resolve xong,
    lúc chưa ai xác nhận muốn chia thế nào). Đường đó đã bỏ hẳn — xem
    tests/test_version_creation_is_guarded.py — nên nhánh đó không còn caller
    và đã dọn theo. Member cũ freeze bằng đường ấy vẫn có split NULL trong
    Iceberg, nên chỗ ĐỌC vẫn phải chịu được None.
    """
    if original_split in KNOWN_SPLIT_NAMES:
        return original_split
    return assign_split(content_sha256, split)


def member_leaf(content_sha256: bytes, split_name: str | None, sorted_ids: list[str]) -> bytes:
    """Hash lá của MỘT member — đơn vị chung của cả hai digest.

    Nhãn PHẢI đi vào lá, không chỉ ảnh: hai version cùng ảnh nhưng khác
    annotation_set_id gắn vào phải ra digest khác nhau, nếu không "version bất
    biến" chỉ đúng cho phần ảnh còn nhãn thì trôi tự do phía sau lưng.

    Tách thành hàm riêng để hai digest dùng đúng cùng một công thức.
    """
    return hashlib.sha256(
        content_sha256.hex().encode("ascii")
        + b":"
        + (split_name or "").encode("ascii")
        + b":"
        + ",".join(sorted_ids).encode("ascii")
    ).digest()


def build_members(
    chunks: Iterable[list[tuple[int, bytes, list[UUID], str | None]]],
    split: SplitRatio,
    max_members: int = MAX_MEMBERS_IN_MEMORY,
) -> tuple[pa.Table, bytes, bytes, int, dict[str, int], set[UUID]]:
    """Dựng bảng member cho MỘT version, kèm hai digest.

    Gom toàn bộ batch rồi trả về một pa.Table để dataset state được ghi trong
    một commit nguyên tử. Đổi lại, toàn bộ member phải nằm vừa RAM lúc freeze.

    `max_members` chặn ngay TRONG vòng lặp chứ không kiểm sau khi gom xong:
    kiểm ở cuối thì RAM đã bị tiêu rồi, chặn ở đó chỉ để báo lỗi cho đẹp chứ
    không cứu được process. Vượt ngưỡng nghĩa là freeze phải tách thành job
    chạy nền ghi theo nhiều commit, không phải nâng con số này lên.
    """
    batches: list[pa.RecordBatch] = []
    accumulator = 0
    # Hash toàn vẹn phụ thuộc thứ tự: cập nhật tuần tự theo seq tăng dần.
    integrity = hashlib.sha256()
    member_count = 0
    # Không khởi cứng {"train":0,"val":0,"test":0}: dataset chỉ có
    # train/test (vd D4LA) không nên hiện "val": 0 gây hiểu nhầm là ĐÃ XÉT
    # nhưng rỗng — key chỉ xuất hiện khi thực sự có ít nhất 1 member thuộc
    # split đó. "unknown" gộp riêng cho member không xác định được split.
    split_counts: dict[str, int] = {}
    all_annotation_set_ids: set[UUID] = set()
    for chunk in chunks:
        if not chunk:
            continue
        if member_count + len(chunk) > max_members:
            raise MembersTooLargeError(
                "dataset version has too many members to freeze in one commit: "
                f"members>{member_count + len(chunk)}, limit={max_members}"
            )
        sequences: list[int] = []
        hashes: list[bytes] = []
        splits: list[str | None] = []
        annotation_id_lists: list[list[str]] = []
        for sequence, content_hash, annotation_set_ids, original_split in chunk:
            split_name = resolve_split(content_hash, original_split, split)
            sequences.append(sequence)
            hashes.append(content_hash)
            splits.append(split_name)
            split_counts[split_name or "unknown"] = split_counts.get(split_name or "unknown", 0) + 1
            sorted_ids = [str(item) for item in sorted(annotation_set_ids)]
            annotation_id_lists.append(sorted_ids)
            all_annotation_set_ids.update(annotation_set_ids)
            leaf = member_leaf(content_hash, split_name, sorted_ids)
            accumulator = (accumulator + int.from_bytes(leaf, "big")) % DIGEST_MODULUS
            # Cùng dữ liệu lá, nhưng cộng dồn TUẦN TỰ và có cả seq: đây là
            # phần phân biệt hash toàn vẹn với content_digest giao hoán.
            integrity.update(
                str(sequence).encode("ascii") + b":" + leaf + b"\n"
            )
        member_count += len(chunk)
        batches.append(
            pa.RecordBatch.from_arrays(
                [
                    pa.array(sequences, pa.int64()),
                    pa.array(hashes, pa.binary(32)),
                    pa.array(splits, pa.string()),
                    pa.array(
                        annotation_id_lists,
                        pa.list_(pa.field("element", pa.string(), nullable=False)),
                    ),
                ],
                schema=MEMBER_BUILD_ARROW_SCHEMA,
            )
        )

    members_table = pa.Table.from_batches(batches, schema=MEMBER_BUILD_ARROW_SCHEMA)
    content_digest = hashlib.sha256(accumulator.to_bytes(32, "big")).digest()
    return (
        members_table,
        integrity.digest(),
        content_digest,
        member_count,
        split_counts,
        all_annotation_set_ids,
    )


def build_manifest(
    chunks: Iterable[list[tuple[int, bytes, list[UUID], str | None]]],
    dataset_name: str,
    dataset_version: str,
    created_by: str,
    selector: dict[str, Any],
    split: SplitRatio,
    seq_watermark: int,
    members_uri: str,
    annotation_set_lookup: Callable[[set[UUID]], dict[str, dict[str, JsonValue]]],
    max_members: int = MAX_MEMBERS_IN_MEMORY,
    image_orientations: dict[str, int] | None = None,
) -> ManifestArtifacts:
    (
        members_table,
        manifest_sha256,
        content_digest,
        member_count,
        split_counts,
        annotation_set_ids,
    ) = build_members(chunks, split, max_members)
    if member_count == 0:
        raise ValueError("selector matched no active image; refusing to freeze an empty version")
    # Snapshot metadata for every annotation set so a frozen version remains
    # readable without joining back to the live registry.
    annotation_sets_snapshot = annotation_set_lookup(annotation_set_ids)
    # Corrected orientations are pinned with the version, so exporting it later writes the same pixels.
    members_hashes = {value.hex() for value in members_table.column("content_sha256").to_pylist()} if image_orientations else set()
    pinned = {digest: value for digest, value in sorted((image_orientations or {}).items()) if digest in members_hashes}
    document = {
        "format": MANIFEST_FORMAT,
        "dataset_name": dataset_name,
        "dataset_version": dataset_version,
        "created_by": created_by,
        "created_at": datetime.now(UTC).isoformat(),
        "selector": selector,
        "split": split.model_dump(),
        "seq_watermark": seq_watermark,
        "member_count": member_count,
        "split_counts": split_counts,
        "members_uri": members_uri,
        "members_columns": ["seq", "content_sha256", "split", "annotation_set_ids"],
        "annotation_sets_snapshot": annotation_sets_snapshot,
        **({"image_orientations": pinned} if pinned else {}),
        "manifest_sha256": manifest_sha256.hex(),
        "manifest_sha256_algorithm": INTEGRITY_DIGEST_ALGORITHM,
        "content_digest": content_digest.hex(),
        "content_digest_algorithm": CONTENT_DIGEST_ALGORITHM,
    }
    return ManifestArtifacts(
        members_table=members_table,
        manifest_document=json.dumps(document, indent=2, sort_keys=True).encode("utf-8"),
        manifest_sha256=manifest_sha256,
        content_digest=content_digest,
        member_count=member_count,
        split_counts=split_counts,
    )
