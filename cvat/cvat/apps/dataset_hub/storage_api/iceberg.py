"""Snapshot-backed dataset state stored in Iceberg.

New freezes overwrite one dataset partition in `dataset_hub.dataset_state`,
record the resulting snapshot ID, and create a permanent Iceberg tag. Reading
a version always time-travels to that snapshot.

Snapshot IDs locate physical history; `content_digest` remains the semantic
identity used by training and comparison. Restoring never rolls the shared
table backward. It reads an old snapshot and writes the selected dataset state
forward as a new snapshot/version.
"""

import logging
import time
from collections.abc import Callable
from typing import TypeVar
from urllib.parse import quote

import pyarrow as pa
from pyiceberg.catalog import Catalog
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.expressions import And, EqualTo, GreaterThan
from pyiceberg.exceptions import CommitFailedException, NoSuchTableError
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.table import Table
from pyiceberg.table.sorting import SortField, SortOrder
from pyiceberg.transforms import IdentityTransform
from pyiceberg.types import FixedType, ListType, LongType, NestedField, StringType

from storage_api.errors import MembersTooLargeError

logger = logging.getLogger(__name__)
CommitResult = TypeVar("CommitResult")


def retry_iceberg_commit(operation: Callable[[], CommitResult], operation_name: str, max_attempts: int) -> CommitResult:
    for attempt in range(1, max_attempts + 1):
        try:
            return operation()
        except CommitFailedException as error:
            if attempt == max_attempts:
                raise
            logger.warning("Retrying concurrent Iceberg commit", extra={
                "operation": operation_name, "attempt": attempt, "error": str(error),
            })
            time.sleep(min(0.1 * 2 ** (attempt - 1), 2))
    raise ValueError("max_attempts must be positive")

# Trần số member nạp vào RAM một lần. ~52 byte/member (32 byte content_sha256
# không nén được + UUID nhãn + seq/split), nên 5 triệu ≈ 260MB dữ liệu, đỉnh
# ~520MB nếu phải sort. Version lớn nhất hiện có là 11.085 member — ngưỡng này
# để chặn tai nạn, không phải để chặn việc dùng bình thường. Vượt ngưỡng thì
# đường đọc phải đổi sang streaming theo row-group chứ không phải nâng số này.
MAX_MEMBERS_IN_MEMORY = 5_000_000

# Mỗi commit Iceberg ghi lại TOÀN BỘ metadata.json và giữ luôn bản cũ. Không
# chặn thì số file metadata tăng tuyến tính theo số lần freeze — đo thật:
# 25 commit sinh 26 file, còn với hai property dưới đây thì đứng yên ở 6.
# `delete-after-commit` là phần thực sự XOÁ; thiếu nó thì chỉ bớt tên trong
# danh sách còn file vẫn nằm lại trên S3.
TABLE_PROPERTIES = {
    "write.metadata.previous-versions-max": "5",
    "write.metadata.delete-after-commit.enabled": "true",
}

CATALOG_NAME = "dataset_hub"
NAMESPACE = "dataset_hub"
DATASET_STATE_TABLE = f"{NAMESPACE}.dataset_state"
ICEBERG_URI_SCHEME = "iceberg"

DATASET_STATE_SCHEMA = Schema(
    NestedField(1, "dataset_id", StringType(), required=True),
    NestedField(2, "seq", LongType(), required=True),
    NestedField(3, "content_sha256", FixedType(32), required=True),
    NestedField(4, "split", StringType(), required=False),
    NestedField(
        5,
        "annotation_set_ids",
        ListType(element_id=6, element_type=StringType(), element_required=True),
        required=True,
    ),
    NestedField(7, "alias_id", StringType(), required=True),
    NestedField(8, "source_system", StringType(), required=True),
    NestedField(9, "original_name", StringType(), required=True),
    NestedField(10, "original_path", StringType(), required=False),
    NestedField(11, "s3_bucket", StringType(), required=True),
    NestedField(12, "s3_key", StringType(), required=True),
    NestedField(13, "mime", StringType(), required=True),
    NestedField(14, "size_bytes", LongType(), required=True),
    # Thuộc tính ảnh — null với audio (xem AUDIO_STATE_FIELDS).
    NestedField(15, "width", LongType(), required=False),
    NestedField(16, "height", LongType(), required=False),
    NestedField(17, "phash64", LongType(), required=False),
    NestedField(18, "attrs_json", StringType(), required=True),
    NestedField(19, "ingested_at", StringType(), required=True),
    NestedField(20, "kind", StringType(), required=False),
    NestedField(21, "duration_ms", LongType(), required=False),
    NestedField(22, "sample_rate", LongType(), required=False),
    NestedField(23, "channels", LongType(), required=False),
)

# Bảng tạo trước khi có audio: ba cột ảnh từng là required, bốn cột cuối chưa
# có. ensure_table() nâng schema tại chỗ; data file cũ vẫn đọc được (cột mới
# đọc ra null, nới required -> optional là thay đổi an toàn của Iceberg).
IMAGE_STATE_FIELDS = ("width", "height", "phash64")
AUDIO_STATE_FIELDS = (
    ("kind", StringType()),
    ("duration_ms", LongType()),
    ("sample_rate", LongType()),
    ("channels", LongType()),
)

DATASET_STATE_PARTITION_SPEC = PartitionSpec(
    PartitionField(source_id=1, field_id=2000, transform=IdentityTransform(), name="dataset_id")
)

DATASET_STATE_SORT_ORDER = SortOrder(SortField(source_id=2, transform=IdentityTransform()))

DATASET_STATE_ARROW_SCHEMA = pa.schema(
    [
        pa.field("dataset_id", pa.string(), nullable=False),
        pa.field("seq", pa.int64(), nullable=False),
        pa.field("content_sha256", pa.binary(32), nullable=False),
        pa.field("split", pa.string(), nullable=True),
        pa.field(
            "annotation_set_ids",
            pa.list_(pa.field("element", pa.string(), nullable=False)),
            nullable=False,
        ),
        pa.field("alias_id", pa.string(), nullable=False),
        pa.field("source_system", pa.string(), nullable=False),
        pa.field("original_name", pa.string(), nullable=False),
        pa.field("original_path", pa.string(), nullable=True),
        pa.field("s3_bucket", pa.string(), nullable=False),
        pa.field("s3_key", pa.string(), nullable=False),
        pa.field("mime", pa.string(), nullable=False),
        pa.field("size_bytes", pa.int64(), nullable=False),
        pa.field("width", pa.int64(), nullable=True),
        pa.field("height", pa.int64(), nullable=True),
        pa.field("phash64", pa.int64(), nullable=True),
        pa.field("attrs_json", pa.string(), nullable=False),
        pa.field("ingested_at", pa.string(), nullable=False),
        pa.field("kind", pa.string(), nullable=True),
        pa.field("duration_ms", pa.int64(), nullable=True),
        pa.field("sample_rate", pa.int64(), nullable=True),
        pa.field("channels", pa.int64(), nullable=True),
    ]
)


def dataset_state_uri(dataset_id: str) -> str:
    return f"{ICEBERG_URI_SCHEME}://{DATASET_STATE_TABLE}?dataset_id={quote(dataset_id, safe='')}"


def sqlalchemy_url(database_url: str) -> str:
    """SqlCatalog đi qua SQLAlchemy, còn phần còn lại của service dùng psycopg3
    trực tiếp. Ép về driver `psycopg` (psycopg3) đã có sẵn thay vì để
    SQLAlchemy mặc định tìm psycopg2 — tránh phải thêm một driver thứ hai chỉ
    cho catalog.
    """
    if database_url.startswith("postgresql+"):
        return database_url
    if database_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + database_url[len("postgresql://") :]
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg://" + database_url[len("postgres://") :]
    return database_url


def sql_catalog(
    database_url: str,
    warehouse: str,
    s3_endpoint: str | None,
    access_key_id: str,
    secret_access_key: str,
    region: str,
    addressing_style: str,
) -> SqlCatalog:
    """Catalog thật cho service — metadata Iceberg nằm trong chính PostgreSQL.

    Tách khỏi IcebergConnector để test dựng được connector trên một catalog
    SQLite + thư mục local, không cần Postgres và S3 thật.
    """
    properties: dict[str, str] = {
        "uri": sqlalchemy_url(database_url),
        "warehouse": warehouse,
        # PyArrowFileIO thay vì fsspec: pyarrow đã là dependency sẵn có,
        # không cần kéo thêm s3fs chỉ để đọc/ghi cùng một bucket.
        "py-io-impl": "pyiceberg.io.pyarrow.PyArrowFileIO",
        "s3.access-key-id": access_key_id,
        "s3.secret-access-key": secret_access_key,
        "s3.region": region,
    }
    if s3_endpoint:
        properties["s3.endpoint"] = s3_endpoint
    if addressing_style == "path":
        properties["s3.path-style-access"] = "true"
    return SqlCatalog(CATALOG_NAME, **properties)


class IcebergConnector:
    def __init__(self, catalog: Catalog) -> None:
        self._catalog = catalog

    def ensure_table(self) -> None:
        """Tạo namespace + bảng nếu chưa có. Gọi lại nhiều lần vô hại."""
        self._catalog.create_namespace_if_not_exists(NAMESPACE)
        state_table = self._catalog.create_table_if_not_exists(
            identifier=DATASET_STATE_TABLE,
            schema=DATASET_STATE_SCHEMA,
            partition_spec=DATASET_STATE_PARTITION_SPEC,
            sort_order=DATASET_STATE_SORT_ORDER,
            properties=TABLE_PROPERTIES,
        )
        self._backfill_properties(state_table, DATASET_STATE_TABLE)
        self._evolve_schema(state_table, DATASET_STATE_TABLE)

    @staticmethod
    def _schema_gaps(table: Table) -> tuple[list[str], list[tuple[str, object]]]:
        fields = {field.name: field for field in table.schema().fields}
        required = [name for name in IMAGE_STATE_FIELDS if name in fields and fields[name].required]
        missing = [(name, kind) for name, kind in AUDIO_STATE_FIELDS if name not in fields]
        return required, missing

    def _evolve_schema(self, table: Table, identifier: str) -> None:
        """Nâng bảng cũ lên schema có audio. Cùng kiểu đua với
        _backfill_properties: hai worker khởi động cùng lúc, bên thua nạp lại
        và chấp nhận nếu bên kia đã nâng giúp. Khác ở chỗ lỗi ở đây KHÔNG được
        nuốt: ghi state với schema cũ sẽ hỏng ở lần freeze đầu tiên, nên báo
        sớm lúc khởi động thì dễ hiểu hơn."""
        required, missing = self._schema_gaps(table)
        if not required and not missing:
            return
        logger.info("evolving Iceberg dataset state schema",
                    extra={"make_optional": required, "add_columns": [name for name, _ in missing]})
        try:
            with table.update_schema() as update:
                for name in required:
                    update.make_column_optional(name)
                for name, kind in missing:
                    update.add_column(name, kind)
        except Exception:
            reloaded = self._catalog.load_table(identifier)
            if self._schema_gaps(reloaded) == ([], []):
                logger.info("Iceberg dataset state schema already evolved by another process")
                return
            raise

    def _stale_properties(self, table: Table) -> dict[str, str]:
        return {
            key: value
            for key, value in TABLE_PROPERTIES.items()
            if table.properties.get(key) != value
        }

    def _backfill_properties(self, table: Table, identifier: str) -> None:
        """Bảng tạo TRƯỚC khi có mấy property này (hoặc trước khi ta đổi giá
        trị) không được create_table_if_not_exists cập nhật — nó chỉ tạo mới.

        So sánh rồi mới ghi: set_properties vô điều kiện sẽ sinh một commit
        metadata MỖI LẦN service khởi động, đúng thứ mà property này sinh ra
        để chặn.

        Hai điểm về đồng thời, cả hai đã gặp thật:

          - API chạy 2 uvicorn worker khởi động CÙNG LÚC. Cả hai thấy property
            stale, cả hai commit, một cái thua và nhận CommitFailedException.
            Đây là đua lành: hai bên muốn đúng một trạng thái cuối, nên nạp
            lại rồi chấp nhận nếu bên kia đã ghi giúp.
          - Không bao giờ để lỗi ở đây giết startup. Property này chỉ điều
            khiển việc DỌN metadata cũ, không liên quan tới tính đúng của dữ
            liệu — service từ chối khởi động vì một tối ưu vận hành là đánh
            đổi sai. Ghi warning rồi chạy tiếp; lần khởi động sau thử lại.
        """
        stale = self._stale_properties(table)
        if not stale:
            return
        logger.info("updating Iceberg table properties", extra={"properties": stale})
        try:
            with table.transaction() as transaction:
                transaction.set_properties(**stale)
        except Exception as error:  # noqa: BLE001 — xem docstring: không được giết startup
            remaining = self._stale_properties(self._catalog.load_table(identifier))
            if not remaining:
                logger.info("Iceberg table properties already applied by another process")
                return
            logger.warning(
                "could not apply Iceberg table properties; continuing without them",
                extra={"properties": remaining, "error": f"{type(error).__name__}: {error}"},
            )

    def check(self) -> None:
        self._catalog.load_table(DATASET_STATE_TABLE)

    def dataset_state_table(self) -> Table:
        try:
            table = self._catalog.load_table(DATASET_STATE_TABLE)
        except NoSuchTableError:
            self.ensure_table()
            return self._catalog.load_table(DATASET_STATE_TABLE)
        # Không có bước khởi động nào gọi ensure_table() cho bảng đã tồn tại,
        # nên bảng cũ được nâng ở lần nạp đầu tiên. So schema chỉ là đọc
        # metadata đã nạp; commit chỉ xảy ra đúng một lần.
        if self._schema_gaps(table) != ([], []):
            self._evolve_schema(table, DATASET_STATE_TABLE)
            table = self._catalog.load_table(DATASET_STATE_TABLE)
        return table

    def _dataset_state_filter(self, dataset_id: str) -> EqualTo:
        return EqualTo("dataset_id", dataset_id)

    def write_dataset_state(self, dataset_id: str, state: pa.Table) -> int:
        def write() -> int:
            table = self.dataset_state_table()
            table.overwrite(state, overwrite_filter=self._dataset_state_filter(dataset_id))
            snapshot = table.current_snapshot()
            if snapshot is None:
                raise RuntimeError(
                    f"Iceberg dataset state has no snapshot after write: dataset_id={dataset_id!r}"
                )
            return int(snapshot.snapshot_id)
        return retry_iceberg_commit(write, "write_dataset_state", 5)

    def delete_dataset_state(self, dataset_id: str) -> None:
        """Xoá partition của một dataset khỏi trạng thái HIỆN TẠI.

        Chỉ gọi khi dataset đã bị xoá khỏi registry. Snapshot cũ không bị đụng
        tới — Iceberg xoá bằng cách ghi một snapshot mới không còn row đó, nên
        `members_snapshot_id` của version cũ vẫn time-travel về được đúng dữ
        liệu như trước. Việc thu hồi dung lượng thật là của
        scripts/maintain_iceberg.py (expire snapshot + data file mồ côi).

        Không có bước này thì partition của dataset đã xoá nằm lại vĩnh viễn:
        không ai đọc được (dataset_versions đã bị xoá cùng) nhưng vẫn phình
        bảng, và GC phải tự lọc chúng ra để không bị chính rác đó chặn — xem
        db/garbage.py::live_dataset_ids.
        """
        def delete() -> None:
            table = self.dataset_state_table()
            table.delete(delete_filter=self._dataset_state_filter(dataset_id))
        retry_iceberg_commit(delete, "delete_dataset_state", 5)

    def tag_dataset_snapshot(self, snapshot_id: int, tag_name: str) -> None:
        def tag() -> None:
            table = self.dataset_state_table()
            table.manage_snapshots().create_tag(snapshot_id, tag_name).commit()
        retry_iceberg_commit(tag, "tag_dataset_snapshot", 5)

    def read_dataset_state(
        self,
        dataset_id: str,
        snapshot_id: int,
        max_members: int,
    ) -> pa.Table:
        table = self.dataset_state_table()
        if table.snapshot_by_id(snapshot_id) is None:
            raise ValueError(
                f"Iceberg snapshot does not exist: dataset_id={dataset_id!r}, snapshot_id={snapshot_id}"
            )
        scan = table.scan(
            row_filter=self._dataset_state_filter(dataset_id),
            snapshot_id=snapshot_id,
        )
        total = sum(task.file.record_count for task in scan.plan_files())
        if total > max_members:
            raise MembersTooLargeError(
                "dataset state has too many members to load in memory: "
                f"dataset_id={dataset_id!r}, snapshot_id={snapshot_id}, "
                f"members={total}, limit={max_members}"
            )
        state = scan.to_arrow()
        if state.num_rows > 1:
            state = state.sort_by("seq")
        return state

    def read_dataset_state_references(self, dataset_id: str, snapshot_id: int) -> list[tuple[str | None, str, str]]:
        """Resolve imported annotation filenames against immutable version names."""
        table = self.dataset_state_table()
        if table.snapshot_by_id(snapshot_id) is None:
            raise ValueError(f"Iceberg snapshot does not exist: dataset_id={dataset_id!r}, snapshot_id={snapshot_id}")
        rows = table.scan(row_filter=self._dataset_state_filter(dataset_id), snapshot_id=snapshot_id,
            selected_fields=("original_path", "original_name", "content_sha256")).to_arrow().to_pylist()
        return [(row["original_path"], row["original_name"], bytes(row["content_sha256"]).hex()) for row in rows]

    def read_dataset_state_labels(self, dataset_id: str, snapshot_id: int) -> list[tuple[str, list[str]]]:
        """Every member of a version with its label set IDs, without the rest of the row."""
        table = self.dataset_state_table()
        if table.snapshot_by_id(snapshot_id) is None:
            raise ValueError(f"Iceberg snapshot does not exist: dataset_id={dataset_id!r}, snapshot_id={snapshot_id}")
        rows = table.scan(row_filter=self._dataset_state_filter(dataset_id), snapshot_id=snapshot_id,
            selected_fields=("content_sha256", "annotation_set_ids")).to_arrow().to_pylist()
        return [(bytes(row["content_sha256"]).hex(), row["annotation_set_ids"]) for row in rows]

    def read_dataset_state_assets(self, dataset_id: str, snapshot_id: int, hashes: list[str]) -> pa.Table:
        """Read only selected immutable images for the inspection panel."""
        from pyiceberg.expressions import In

        table = self.dataset_state_table()
        if table.snapshot_by_id(snapshot_id) is None:
            raise ValueError(f"Iceberg snapshot does not exist: dataset_id={dataset_id!r}, snapshot_id={snapshot_id}")
        return table.scan(row_filter=And(self._dataset_state_filter(dataset_id),
            In("content_sha256", [bytes.fromhex(value) for value in hashes])), snapshot_id=snapshot_id).to_arrow()

    def read_dataset_state_page(
        self,
        dataset_id: str,
        snapshot_id: int,
        cursor_seq: int | None,
        limit: int,
        split: str | None,
    ) -> pa.Table:
        row_filter: EqualTo | And = self._dataset_state_filter(dataset_id)
        if cursor_seq is not None:
            row_filter = And(row_filter, GreaterThan("seq", cursor_seq))
        if split is not None:
            row_filter = And(row_filter, EqualTo("split", split))
        table = self.dataset_state_table()
        if table.snapshot_by_id(snapshot_id) is None:
            raise ValueError(
                f"Iceberg snapshot does not exist: dataset_id={dataset_id!r}, snapshot_id={snapshot_id}"
            )
        scan = table.scan(row_filter=row_filter, snapshot_id=snapshot_id, limit=limit + 1)
        page = scan.to_arrow()
        if page.num_rows > 1:
            page = page.sort_by("seq")
        return page
