"""Maintain the dataset state table. Dry-run by default.

Ba thứ tăng không giới hạn nếu không ai dọn:

  1. Snapshot — mỗi lần freeze là một commit `overwrite`, tức một snapshot mới.
     Snapshot cũ giữ nguyên data file của partition đã bị ghi đè, nên dung
     lượng tăng theo SỐ LẦN freeze chứ không theo số version đang sống.
  2. Data file mồ côi — sau khi snapshot bị expire, file mà chỉ nó tham chiếu
     không còn ai trỏ tới nhưng vẫn nằm trên S3. Iceberg không tự xoá.
Chạy trong container storage-api:

    # xem trước, không xoá gì
    docker compose exec -T storage-api python - < cvat/cvat/apps/dataset_hub/dataset_hub_tools/maintain_iceberg.py
    # thực thi
    docker compose exec -T storage-api python - < cvat/cvat/apps/dataset_hub/dataset_hub_tools/maintain_iceberg.py -- --apply
"""

import sys
from datetime import UTC, datetime, timedelta

from pyiceberg.table.update.snapshot import ExpireSnapshots
from storage_api.database import DatabaseConnector
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings

# Giữ snapshot trong bao lâu. Snapshot còn sống = time-travel về đúng trạng
# thái lúc đó còn chạy được; hết hạn thì `members_snapshot_id` của version cũ
# thành con số chết (partition vẫn đọc bình thường vì nó nằm ở snapshot hiện
# tại — chỉ mất khả năng xem lại lịch sử ghi).
SNAPSHOT_RETENTION_DAYS = 7

# Không đụng file mới hơn ngưỡng này: một commit đang bay đã ghi data file
# nhưng CHƯA cập nhật metadata, nhìn từ ngoài không khác gì file mồ côi. Xoá
# nhầm nó là phá hỏng commit đó.
ORPHAN_MIN_AGE_HOURS = 24


def build_context() -> tuple[S3Connector, IcebergConnector, DatabaseConnector]:
    settings = load_settings()
    database = DatabaseConnector(settings.database_url, 1, 4)
    database.open()
    s3 = S3Connector(
        internal_endpoint=settings.s3_internal_endpoint,
        public_endpoint=settings.s3_public_endpoint,
        access_key_id=settings.s3_access_key_id,
        secret_access_key=settings.s3_secret_access_key,
        region=settings.s3_region,
        addressing_style=settings.s3_addressing_style,
        bucket=settings.s3_bucket,
        key_prefix=settings.s3_key_prefix,
        presigned_url_ttl_seconds=settings.presigned_url_ttl_seconds,
        max_pool_connections=8,
    )
    iceberg = IcebergConnector(
        sql_catalog(
            database_url=settings.database_url,
            warehouse=f"s3://{settings.s3_bucket}/{s3.curated_root}iceberg",
            s3_endpoint=settings.s3_internal_endpoint,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key,
            region=settings.s3_region,
            addressing_style=settings.s3_addressing_style,
        )
    )
    return s3, iceberg, database


def referenced_files(table: object) -> set[str]:
    """Mọi data file mà BẤT KỲ snapshot còn sống nào tham chiếu.

    Phải quét tất cả snapshot chứ không chỉ snapshot hiện tại: snapshot cũ vẫn
    trong metadata nghĩa là time-travel về nó còn hợp lệ, xoá file của nó là
    làm hỏng chính khả năng đó.
    """
    files: set[str] = set()
    for snapshot in table.snapshots():  # type: ignore[attr-defined]
        for manifest in snapshot.manifests(table.io):  # type: ignore[attr-defined]
            for entry in manifest.fetch_manifest_entry(table.io, discard_deleted=False):  # type: ignore[attr-defined]
                files.add(entry.data_file.file_path)
    return files


def report_snapshots(label: str, table: object) -> list:
    snapshots = list(table.snapshots())  # type: ignore[attr-defined]
    current = table.current_snapshot()  # type: ignore[attr-defined]
    protected_ids = {
        reference.snapshot_id
        for reference in table.refs().values()  # type: ignore[attr-defined]
    }
    cutoff = datetime.now(UTC) - timedelta(days=SNAPSHOT_RETENTION_DAYS)
    expirable = [
        snapshot
        for snapshot in snapshots
        if datetime.fromtimestamp(snapshot.timestamp_ms / 1000, UTC) < cutoff
        and (current is None or snapshot.snapshot_id != current.snapshot_id)
        and snapshot.snapshot_id not in protected_ids
    ]
    print(
        f"snapshot {label:11}: {len(snapshots)} tổng, "
        f"{len(protected_ids)} được tag/branch giữ, "
        f"{len(expirable)} có thể expire sau {SNAPSHOT_RETENTION_DAYS} ngày"
    )
    return expirable


def expire(table: object, expirable: list, apply: bool) -> None:
    if not expirable:
        return
    if not apply:
        print(f"  (dry-run) sẽ expire {len(expirable)} snapshot")
        return
    cutoff = datetime.now(UTC) - timedelta(days=SNAPSHOT_RETENTION_DAYS)
    with table.transaction() as transaction:  # type: ignore[attr-defined]
        ExpireSnapshots(transaction).older_than(cutoff).commit()
    print(f"  đã expire {len(expirable)} snapshot")


def orphan_data_files(s3: S3Connector, tables: list[object]) -> list[tuple[str, int]]:
    live: set[str] = set()
    for table in tables:
        live.update(referenced_files(table))
    age_cutoff = datetime.now(UTC).timestamp() - ORPHAN_MIN_AGE_HOURS * 3600
    prefix = f"{s3.curated_root}iceberg/"
    orphans: list[tuple[str, int]] = []
    for key, size, modified in s3.list_objects(s3.bucket, prefix):
        if "/data/" not in key or not key.endswith(".parquet"):
            continue
        if modified > age_cutoff:
            continue
        if f"s3://{s3.bucket}/{key}" in live:
            continue
        orphans.append((key, size))
    return orphans


def delete(s3: S3Connector, label: str, items: list[tuple[str, int]], apply: bool) -> None:
    if not items:
        print(f"{label:20}: 0")
        return
    total = sum(size for _, size in items)
    print(f"{label:20}: {len(items)} file, {total / 1e6:.1f} MB")
    if not apply:
        for key, _ in items[:3]:
            print(f"  (dry-run) {key}")
        if len(items) > 3:
            print(f"  (dry-run) … và {len(items) - 3} file nữa")
        return
    for key, _ in items:
        s3.delete_object(key)
    print(f"  đã xoá {len(items)} file, giải phóng {total / 1e6:.1f} MB")


def main() -> int:
    apply = "--apply" in sys.argv
    if not apply:
        print(">>> CHẾ ĐỘ XEM TRƯỚC — không xoá gì. Thêm --apply để thực thi.\n")

    s3, iceberg, database = build_context()
    table = iceberg.dataset_state_table()
    expirable = report_snapshots("state", table)
    expire(table, expirable, apply)
    refreshed_table = iceberg.dataset_state_table()
    delete(s3, "data file mồ côi", orphan_data_files(s3, [refreshed_table]), apply)

    database.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
