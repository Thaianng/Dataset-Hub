"""Thu gom blob CAS không còn ai tham chiếu — logic dùng chung giữa
scripts/collect_garbage.py (chạy tay, quét TOÀN kho, mặc định grace 7 ngày) và
routers/datasets.py::delete_dataset (chạy đồng bộ trong request, giới hạn
ĐÚNG tập content_sha256 vừa mất alias vì lần xoá đó).

`delete_dataset()` cố ý không đụng `blobs`/`images` — xem db/garbage.py cho lý
do đầy đủ. Module này là phần "đếm lại tham chiếu rồi xoá thật" dùng chung cho
cả hai nơi gọi, để hai chỗ không lệch nhau logic loại trừ Iceberg.
"""

from typing import Any

from storage_api.database import DatabaseConnector
from storage_api.iceberg import IcebergConnector
from storage_api.s3 import S3Connector

# Trần số blob xử lý ĐỒNG BỘ trong một request HTTP xoá dataset. Vượt ngưỡng
# này (dataset khổng lồ, hoặc trùng lúc kho đang tồn nhiều rác cũ) thì DỪNG
# LẠI thay vì xoá tiếp — im lặng bỏ qua phần còn thiếu sẽ để lại rác không ai
# biết, còn xoá hết thì một request DELETE có thể treo hàng chục phút (đã xảy
# ra thật: xoá S3 tuần tự ~0.08s/object, vài chục nghìn object thì vượt xa
# timeout HTTP thông thường). Phần còn lại vẫn là ứng viên hợp lệ cho lần chạy
# scripts/collect_garbage.py định kỳ tiếp theo — không mất, chỉ trễ.
MAX_SYNC_DELETE = 1000


def iceberg_referenced_hashes(
    iceberg: IcebergConnector, database: DatabaseConnector
) -> set[bytes]:
    """content_sha256 mà một version Iceberg ĐỌC ĐƯỢC còn cần tới.

    Quét snapshot hiện tại (mọi dataset đang sống) và mọi
    `dataset_versions.members_snapshot_id` (version đã đóng băng, đọc bằng
    time-travel) — LỌC THEO DATASET CÒN SỐNG, xem db/garbage.py::live_dataset_ids
    để biết vì sao bỏ bước lọc này thì GC tự vô hiệu hoá chính nó.
    """
    table = iceberg.dataset_state_table()
    live = database.live_dataset_ids()
    snapshot_ids: set[int] = set()
    current = table.current_snapshot()
    if current is not None:
        snapshot_ids.add(int(current.snapshot_id))
    snapshot_ids.update(database.pinned_snapshot_ids())

    hashes: set[bytes] = set()
    for snapshot_id in sorted(snapshot_ids):
        if table.snapshot_by_id(snapshot_id) is None:
            # Version ghim một snapshot đã bị expire — không đọc lại được nữa,
            # nên nó cũng không giữ hộ nội dung nào.
            continue
        rows = table.scan(
            snapshot_id=snapshot_id,
            selected_fields=("dataset_id", "content_sha256"),
        ).to_arrow()
        for dataset_id, content_sha256 in zip(
            rows.column("dataset_id").to_pylist(),
            rows.column("content_sha256").to_pylist(),
            strict=True,
        ):
            if dataset_id not in live:
                continue
            if content_sha256 is not None:
                hashes.add(content_sha256)
    return hashes


def collect_orphan_blobs_among(
    database: DatabaseConnector,
    s3: S3Connector,
    iceberg: IcebergConnector,
    candidate_hashes: list[bytes],
) -> dict[str, Any]:
    """Xoá NGAY những content_sha256 trong `candidate_hashes` đã hết mọi tham
    chiếu — dùng cho routers/datasets.py::delete_dataset với đúng tập hash vừa
    mất alias vì lần xoá đó. KHÔNG quét toàn bảng `blobs` (khác
    scripts/collect_garbage.py) nên không đụng tới rác tồn đọng từ trước, chỉ
    dọn đúng phần do chính request này gây ra.

    Cắt ở MAX_SYNC_DELETE nếu candidate_hashes lớn hơn — phần còn lại vẫn là
    rác hợp lệ, để lần chạy scripts/collect_garbage.py định kỳ dọn nốt.

    Xoá PostgreSQL TRƯỚC, object S3 SAU — thứ tự không đổi được (xem
    scripts/collect_garbage.py::collect).
    """
    if not candidate_hashes:
        return {"deleted_blobs": 0, "bytes_freed": 0}
    protected = iceberg_referenced_hashes(iceberg, database)
    remaining = [h for h in candidate_hashes if h not in protected][:MAX_SYNC_DELETE]
    candidates = database.unreferenced_blobs_among(remaining)
    if not candidates:
        return {"deleted_blobs": 0, "bytes_freed": 0}

    size_by_key = {entry["s3_key"]: entry["size_bytes"] for entry in candidates}
    deleted_blobs = 0
    bytes_freed = 0
    keys = database.delete_unreferenced_blobs(
        [entry["content_sha256"] for entry in candidates]
    )
    for key in keys:
        s3.delete_object(key)
        deleted_blobs += 1
        bytes_freed += size_by_key.get(key, 0)
    return {"deleted_blobs": deleted_blobs, "bytes_freed": bytes_freed}
