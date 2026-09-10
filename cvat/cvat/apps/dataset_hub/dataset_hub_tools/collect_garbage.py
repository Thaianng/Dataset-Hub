"""Thu gom nội dung CAS không còn ai tham chiếu. Dry-run mặc định.

`delete_dataset()` cố ý không đụng `blobs`/`images`: CAS là content-addressed
nên một nội dung có thể đang được dataset khác alias tới, xoá theo dataset là
sai. Cái thiếu là ai đó đi đếm lại — nội dung rơi về 0 tham chiếu nằm lại vĩnh
viễn trong Postgres và trên `blobs/`. Script này là phần đếm lại đó.

Quyền sống của một byte không thuộc về dataset nào, nó thuộc về SỐ THAM CHIẾU.
Bốn nguồn tham chiếu, thiếu một cái là mất dữ liệu:

  image_aliases.content_sha256        mỗi lần nộp một ảnh
  annotation_sets.content_sha256      chính artifact nhãn
  annotation_set_assets.content_sha256  ảnh mà một bộ nhãn trỏ tới
  Iceberg dataset_state.content_sha256  member của version đã đóng băng

Cái thứ tư là cái dễ quên nhất — xem `iceberg_referenced_hashes` bên dưới.

Chạy trong container storage-api (nơi có sẵn env S3/DB):

    # xem trước, không xoá gì
    docker compose exec -T storage-api python - < cvat/cvat/apps/dataset_hub/dataset_hub_tools/collect_garbage.py
    # thực thi
    docker compose exec -T storage-api python - < cvat/cvat/apps/dataset_hub/dataset_hub_tools/collect_garbage.py -- --apply
    # hạ grace CHO RIÊNG LẦN CHẠY NÀY (vd dọn tồn đọng của môi trường test)
    docker compose exec -T storage-api python - < cvat/cvat/apps/dataset_hub/dataset_hub_tools/collect_garbage.py \\
        -- --grace-hours 0 --apply
"""

import sys
from datetime import UTC, datetime
from typing import Any

from storage_api.database import DatabaseConnector
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings

# Chỉ đụng blob đã tồn tại lâu hơn ngưỡng này. KHÔNG phải để chống race với
# một commit đang bay — chuyện đó do khoá hàng của PostgreSQL lo (xem
# `collect` bên dưới) — mà để một nội dung vừa land nhưng chưa kịp commit
# alias không bị coi là rác ngay trong cửa sổ vài giây đó. 7 ngày khớp
# "grace 7 ngày" của ARCHITECTURE.md.
BLOB_GRACE_HOURS = 24 * 7

# Pass 2 không đụng object mới hơn ngưỡng này: `copy_to_cas` ghi S3 TRƯỚC khi
# transaction commit dòng `blobs`, nên giữa hai thời điểm đó một object hợp lệ
# nhìn từ ngoài không khác gì rác. Cùng lý do với ORPHAN_MIN_AGE_HOURS trong
# cvat/cvat/apps/dataset_hub/dataset_hub_tools/maintain_iceberg.py.
S3_SWEEP_MIN_AGE_HOURS = 24

# Số blob xử lý mỗi transaction. Đủ lớn để không tốn 39.000 round-trip, đủ nhỏ
# để không giữ khoá hàng trên cả bảng trong lúc ingest đang chạy.
DELETE_CHUNK = 500


def parse_grace_hours(argv: list[str]) -> int:
    """`--grace-hours N` ghi đè BLOB_GRACE_HOURS cho RIÊNG lần chạy này.

    Cờ chứ không phải hằng số sửa tay: hạ grace là nới một điều kiện an toàn,
    nên nó phải là quyết định của người gõ lệnh cho một lần chạy cụ thể (dọn
    tồn đọng của môi trường test) chứ không phải mặc định mới cho mọi lần chạy
    về sau.
    """
    if "--grace-hours" not in argv:
        return BLOB_GRACE_HOURS
    index = argv.index("--grace-hours")
    if index + 1 >= len(argv):
        raise SystemExit("--grace-hours cần một số giờ đi kèm")
    hours = int(argv[index + 1])
    if hours < 0:
        raise SystemExit(f"--grace-hours không được âm: {hours}")
    return hours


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


def iceberg_referenced_hashes(
    iceberg: IcebergConnector, database: DatabaseConnector
) -> set[bytes]:
    """content_sha256 mà một version ĐỌC ĐƯỢC còn cần tới.

    Iceberg KHÔNG có cơ chế nào tự bảo vệ những hash này. `expire_snapshots` và
    `remove_orphan_files` chỉ biết tới file của CHÍNH bảng Iceberg (dưới
    `curated/iceberg/`). Blob trong `blobs/` được tham chiếu BẰNG GIÁ TRỊ — một
    cột `s3_key` kiểu chuỗi — chứ không phải là data file của bảng, nên Iceberg
    không biết chúng tồn tại: nó không xoá nhầm, nhưng cũng không giữ hộ. Cái
    Iceberg cho ở đây không phải cơ chế GC mà là một nguồn sự thật đọc được
    theo snapshot; việc hỏi nó là của script này.

    Quét đúng hai nhóm snapshot, không phải mọi snapshot còn lưu:

      - snapshot hiện tại: trạng thái đang sống của mọi dataset;
      - mọi `dataset_versions.members_snapshot_id`: version đã đóng băng, đọc
        bằng time-travel về đúng snapshot đó.

    Snapshot cũ KHÔNG được version nào ghim là lịch sử ghi thuần tuý (bị
    `overwrite` của lần freeze sau thay thế) — `maintain_iceberg.py` expire
    chúng sau 7 ngày. Coi chúng là tham chiếu sống sẽ giữ lại vĩnh viễn mọi
    nội dung từng đi qua hệ thống, tức là GC không bao giờ thu được gì.

    Và LỌC THEO DATASET CÒN SỐNG trong cả hai nhóm — xem
    db/garbage.py::live_dataset_ids để biết vì sao bỏ bước này thì GC tự vô
    hiệu hoá chính nó.
    """
    table = iceberg.dataset_state_table()
    live = database.live_dataset_ids()
    snapshot_ids: set[int] = set()
    current = table.current_snapshot()
    if current is not None:
        snapshot_ids.add(int(current.snapshot_id))
    snapshot_ids.update(database.pinned_snapshot_ids())

    hashes: set[bytes] = set()
    orphan_partitions: set[str] = set()
    for snapshot_id in sorted(snapshot_ids):
        if table.snapshot_by_id(snapshot_id) is None:
            # Version ghim một snapshot đã bị expire — không đọc lại được nữa,
            # nên nó cũng không giữ hộ nội dung nào. Báo ra chứ không im lặng:
            # đây là dấu hiệu maintain_iceberg.py đã expire quá tay.
            print(f"  ! snapshot {snapshot_id} do một version ghim đã không còn tồn tại")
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
                orphan_partitions.add(str(dataset_id))
                continue
            if content_sha256 is not None:
                hashes.add(content_sha256)
    print(f"tham chiếu Iceberg: {len(hashes)} nội dung, từ {len(snapshot_ids)} snapshot")
    if orphan_partitions:
        print(
            f"  {len(orphan_partitions)} partition Iceberg của dataset đã xoá, còn sót "
            "trong snapshot lịch sử — bỏ qua (xem db/garbage.py::live_dataset_ids)"
        )
    return hashes


def collect(
    database: DatabaseConnector,
    s3: S3Connector,
    doomed: list[dict[str, Any]],
    apply: bool,
) -> None:
    """Xoá dòng PostgreSQL TRƯỚC, object S3 SAU. Thứ tự này không đổi được.

    Ngược lại (S3 trước) thì một lần đứt giữa chừng để lại dòng `blobs` trỏ
    vào object không tồn tại — đọc ảnh đó về sau lỗi 404 mà không ai biết vì
    sao. Theo thứ tự này, đứt giữa chừng chỉ để lại object không còn dòng nào
    trỏ tới: tốn chỗ, vô hình, và `sweep_s3_orphans` dọn được ở lần chạy sau.

    Điều kiện mồ côi được kiểm LẠI trong transaction xoá — xem
    db/garbage.py::delete_unreferenced_blobs — nên kết quả quét ở trên chỉ là
    ứng viên, không phải quyết định cuối cùng.
    """
    if not doomed:
        print("nội dung mồ côi   : 0")
        return
    total_bytes = sum(entry["size_bytes"] for entry in doomed)
    print(f"nội dung mồ côi   : {len(doomed)} blob, {total_bytes / 1e6:.1f} MB")
    if not apply:
        for entry in doomed[:3]:
            print(f"  (dry-run) {entry['s3_key']}  {entry['size_bytes'] / 1e3:.0f} KB")
        if len(doomed) > 3:
            print(f"  (dry-run) … và {len(doomed) - 3} blob nữa")
        return

    deleted_rows = 0
    deleted_objects = 0
    freed = 0
    size_by_key = {entry["s3_key"]: entry["size_bytes"] for entry in doomed}
    for start in range(0, len(doomed), DELETE_CHUNK):
        chunk = doomed[start : start + DELETE_CHUNK]
        keys = database.delete_unreferenced_blobs([entry["content_sha256"] for entry in chunk])
        deleted_rows += len(keys)
        for key in keys:
            s3.delete_object(key)
            deleted_objects += 1
            freed += size_by_key.get(key, 0)
    skipped = len(doomed) - deleted_rows
    if skipped:
        print(f"  {skipped} blob đã có tham chiếu mới từ lúc quét — bỏ qua")
    print(
        f"  đã xoá {deleted_rows} dòng blobs/images và {deleted_objects} object, "
        f"giải phóng {freed / 1e6:.1f} MB"
    )


def sweep_s3_orphans(database: DatabaseConnector, s3: S3Connector, apply: bool) -> None:
    """Object dưới `blobs/` không còn dòng `blobs` nào trỏ tới.

    Dọn phần dở dang của `collect` (đứt giữa xoá-DB và xoá-S3) và của
    `copy_to_cas` (ghi S3 xong nhưng transaction commit hỏng).
    """
    known = database.known_blob_keys()
    if not known:
        # Bảng blobs rỗng + S3 đầy object = đang trỏ nhầm database, hoặc schema
        # chưa nạp xong. Quét tiếp trong trạng thái đó sẽ xoá SẠCH lake. Không
        # có trường hợp hợp lệ nào cần pass này chạy trên bảng rỗng.
        print("object S3 mồ côi  : BỎ QUA — bảng blobs rỗng, từ chối coi mọi object là rác")
        return
    age_cutoff = datetime.now(UTC).timestamp() - S3_SWEEP_MIN_AGE_HOURS * 3600
    orphans = [
        (key, size)
        for key, size, modified in s3.list_objects(s3.bucket, s3.blobs_root)
        if modified <= age_cutoff and key not in known
    ]
    if not orphans:
        print("object S3 mồ côi  : 0")
        return
    total = sum(size for _, size in orphans)
    print(f"object S3 mồ côi  : {len(orphans)} object, {total / 1e6:.1f} MB")
    if not apply:
        for key, _ in orphans[:3]:
            print(f"  (dry-run) {key}")
        if len(orphans) > 3:
            print(f"  (dry-run) … và {len(orphans) - 3} object nữa")
        return
    for key, _ in orphans:
        s3.delete_object(key)
    print(f"  đã xoá {len(orphans)} object, giải phóng {total / 1e6:.1f} MB")


def reconcile_quarantine_ledger(
    database: DatabaseConnector, s3: S3Connector, apply: bool
) -> None:
    """Sổ quarantine trỏ vào byte đã hết hạn thì phải nói đúng là không còn.

    KHÔNG xoá dòng — xem db/garbage.py::clear_dangling_quarantine_keys.
    """
    existing = {key for key, _, _ in s3.list_objects(s3.bucket, s3.raw_root + "quarantine/")}
    if not apply:
        dangling = database.count_dangling_quarantine_keys(existing, S3_SWEEP_MIN_AGE_HOURS)
        print(f"sổ quarantine     : {len(existing)} object còn trên S3, {dangling} con trỏ treo")
        if dangling:
            print(f"  (dry-run) sẽ đưa {dangling} cột quarantine_key về NULL, giữ nguyên dòng")
        return
    cleared = database.clear_dangling_quarantine_keys(existing, S3_SWEEP_MIN_AGE_HOURS)
    print(
        f"sổ quarantine     : {len(existing)} object còn trên S3, "
        f"{cleared} con trỏ treo đã đưa về NULL"
    )


def main() -> int:
    apply = "--apply" in sys.argv
    grace_hours = parse_grace_hours(sys.argv)
    if not apply:
        print(">>> CHẾ ĐỘ XEM TRƯỚC — không xoá gì. Thêm --apply để thực thi.\n")
    if grace_hours != BLOB_GRACE_HOURS:
        print(
            f">>> grace hạ xuống {grace_hours}h cho lần chạy này "
            f"(mặc định {BLOB_GRACE_HOURS}h)\n"
        )

    s3, iceberg, database = build_context()
    try:
        protected = iceberg_referenced_hashes(iceberg, database)
        candidates = database.unreferenced_blobs(grace_hours)
        doomed = [
            entry for entry in candidates if entry["content_sha256"] not in protected
        ]
        held = len(candidates) - len(doomed)
        if held:
            print(f"  {held} blob hết alias nhưng CÒN trong version đã đóng băng — giữ lại")
        collect(database, s3, doomed, apply)
        sweep_s3_orphans(database, s3, apply)
        reconcile_quarantine_ledger(database, s3, apply)
    finally:
        database.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
