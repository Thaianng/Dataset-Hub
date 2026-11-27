"""Sổ lô ingest ảnh."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


@dataclass(frozen=True)
class AudioRow:
    """Một bản ghi âm mới: ghi thành `blobs` (byte) + `audio` (thuộc tính âm thanh)."""

    content_sha256: bytes
    s3_bucket: str
    s3_key: str
    size_bytes: int
    mime: str
    duration_ms: int
    sample_rate: int
    channels: int
    codec: str
    bit_rate: int | None
    ingest_date: date


@dataclass(frozen=True)
class ImageRow:
    """Một ảnh mới: ghi thành hai dòng, `blobs` (byte) + `images` (thuộc tính ảnh)."""

    content_sha256: bytes
    s3_bucket: str
    s3_key: str
    size_bytes: int
    mime: str
    width: int
    height: int
    channels: int
    phash64: int
    exif: dict[str, str]
    capture_ts: datetime | None
    ingest_date: date


@dataclass(frozen=True)
class AliasRow:
    alias_id: UUID
    content_sha256: bytes
    dataset_id: UUID
    source_system: str
    original_name: str
    original_path: str | None
    landing_key: str
    batch_id: str
    attrs: dict[str, Any]
    ingest_date: date


@dataclass(frozen=True)
class QuarantineRow:
    batch_id: str
    landing_key: str
    original_name: str
    reason: str
    quarantine_key: str | None


@dataclass(frozen=True)
class IngestBatchItemRow:
    item_index: int
    landing_key: str
    original_name: str
    original_path: str | None
    result_status: str
    content_sha256: bytes | None
    alias_id: UUID | None
    error: str | None
    replaced_alias_id: UUID | None = None


@dataclass(frozen=True)
class BatchCounters:
    n_scanned: int = 0
    n_new: int = 0
    n_dup_in_batch: int = 0
    n_dup_in_lake: int = 0
    n_corrupt: int = 0


@dataclass(frozen=True)
class BatchState:
    batch_id: str
    dataset_id: UUID
    source_system: str
    status: str
    counters: BatchCounters


def batch_state_on_connection(connection: Connection, batch_id: str) -> BatchState | None:
    row = connection.execute(
        """
        SELECT batch_id, dataset_id, source_system, status,
               n_scanned, n_new, n_dup_in_batch, n_dup_in_lake, n_corrupt
        FROM ingest_batches WHERE batch_id = %s
        """,
        (batch_id,),
    ).fetchone()
    if row is None:
        return None
    return BatchState(
        batch_id=str(row[0]),
        dataset_id=row[1],
        source_system=str(row[2]),
        status=str(row[3]),
        counters=BatchCounters(
            n_scanned=int(row[4]),
            n_new=int(row[5]),
            n_dup_in_batch=int(row[6]),
            n_dup_in_lake=int(row[7]),
            n_corrupt=int(row[8]),
        ),
    )


def batch_state(pool: ConnectionPool, batch_id: str) -> BatchState | None:
    with pool.connection() as connection:
        return batch_state_on_connection(connection, batch_id)


def batch_items(pool: ConnectionPool, batch_id: str) -> list[IngestBatchItemRow]:
    with pool.connection() as connection:
        rows = connection.execute(
            """
            SELECT item_index, landing_key, original_name, original_path,
                   result_status, content_sha256, alias_id, error, replaced_alias_id
            FROM ingest_batch_items
            WHERE batch_id = %s
            ORDER BY item_index
            """,
            (batch_id,),
        ).fetchall()
    return [
        IngestBatchItemRow(
            item_index=int(row[0]),
            landing_key=str(row[1]),
            original_name=str(row[2]),
            original_path=None if row[3] is None else str(row[3]),
            result_status=str(row[4]),
            content_sha256=None if row[5] is None else bytes(row[5]),
            alias_id=row[6],
            error=None if row[7] is None else str(row[7]),
            replaced_alias_id=row[8],
        )
        for row in rows
    ]


def begin_batch_on_connection(
    connection: Connection, batch_id: str, dataset_id: UUID, source_system: str
) -> None:
    connection.execute(
        """
        INSERT INTO ingest_batches (batch_id, dataset_id, source_system, status)
        VALUES (%s, %s, %s, 'running')
        ON CONFLICT (batch_id) DO UPDATE
        SET status = 'running',
            started_at = clock_timestamp(),
            ended_at = NULL,
            error_msg = NULL
        """,
        (batch_id, dataset_id, source_system),
    )


def begin_batch(pool: ConnectionPool, batch_id: str, dataset_id: UUID, source_system: str) -> None:
    with pool.connection() as connection:
        begin_batch_on_connection(connection, batch_id, dataset_id, source_system)


def fail_batch_on_connection(connection: Connection, batch_id: str, message: str) -> None:
    connection.execute(
        """
        UPDATE ingest_batches
        -- status != 'success' bắt buộc: nếu một request TRÙNG batch_id
        -- khác đã commit thành công trước khi request này tới bước
        -- fail_batch (race giữa hai lần NiFi gọi cùng batch_id, vd retry
        -- chồng lấn với request gốc), ghi đè 'failed' lên đây sẽ làm
        -- MẤT trạng thái thành công thật — lần sau đọc batch_state() sẽ
        -- chạy lại toàn bộ transaction từ đầu dù dữ liệu đã đúng.
        -- Xác nhận bằng test tái tạo race thật (2 request đồng thời).
        SET status = 'failed', ended_at = clock_timestamp(), error_msg = %s
        WHERE batch_id = %s AND status != 'success'
        """,
        (message[:2000], batch_id),
    )


def fail_batch(pool: ConnectionPool, batch_id: str, message: str) -> None:
    with pool.connection() as connection:
        fail_batch_on_connection(connection, batch_id, message)


def acquire_batch_lock(pool: ConnectionPool, batch_id: str):
    """Context manager giữ MỘT connection xuyên suốt vòng đời một request
    commit, khoá bằng pg_advisory_lock(batch_id) — SESSION-level, không
    phải pg_advisory_XACT_lock.

    Vì sao SESSION-level chứ không phải transaction-level: nếu commit_batch
    fail giữa chừng (vd ForeignKeyViolation), transaction bị PostgreSQL đưa
    vào trạng thái aborted — caller PHẢI connection.rollback() trước khi ghi
    được status='failed' trên cùng connection đó (InFailedSqlTransaction
    nếu không). Một advisory lock kiểu _xact_ sẽ tự release NGAY khi
    rollback đó chạy — mở lại đúng khoảng hở race mà lock này tồn tại để
    đóng. Lock session-level sống sót qua rollback, chỉ mất khi unlock
    tường minh (finally bên dưới) hoặc connection đóng.

    Vì sao cần lock này: batch_state()/begin_batch()/commit_batch() trước
    đây mỗi hàm tự mở connection RIÊNG từ pool — hai request cùng batch_id
    (NiFi retry chồng lấn request gốc, hoặc client gọi lại quá sớm) có thể
    cùng đọc thấy "chưa tồn tại", cùng chạy resolve_name_replacements độc
    lập, và tạo hai alias khác nhau cùng supersede một alias cũ — request
    chạy transaction sau bị ForeignKeyViolation vì alias nó định supersede
    đã bị request kia thay đổi. Xác nhận bằng test tái tạo race thật (2
    curl chạy song song, cùng batch_id).

    pg_advisory_lock nhận bigint — hashtext(batch_id) đủ để phân biệt (va
    chạm hash khiến hai batch_id khác nhau tạm thời chờ nhau, không gây sai
    kết quả, chỉ mất một chút song song — chấp nhận được vì batch_id không
    phải khoá tần suất cao ở đường nóng).
    """

    @contextmanager
    def _acquire() -> Iterator[Connection]:
        with pool.connection() as connection:
            connection.execute("SELECT pg_advisory_lock(hashtext(%s))", (batch_id,))
            try:
                yield connection
            finally:
                # unlock TRƯỚC KHI connection về lại pool: nếu không, lock
                # session-level sống sót cùng connection và có thể vẫn giữ
                # khi connection được tái sử dụng cho request khác — dễ gây
                # deadlock giả (một batch_id bị khoá "vĩnh viễn" bởi chính
                # session cũ đã xong việc từ lâu).
                connection.execute("SELECT pg_advisory_unlock(hashtext(%s))", (batch_id,))

    return _acquire()


def commit_batch_on_connection(
    connection: Connection,
    batch_id: str,
    images: list[ImageRow],
    aliases: list[AliasRow],
    quarantined: list[QuarantineRow],
    batch_items: list[IngestBatchItemRow],
    counters: BatchCounters,
    supersede_pairs: list[tuple[UUID, UUID]] | None = None,
    audio: list[AudioRow] | None = None,
) -> None:
    """Một transaction duy nhất: nội dung mới, alias, quarantine, sổ lô.

    supersede_pairs: (alias_id cũ, alias_id mới) — alias cũ, cùng tên
    khác content_sha256 với alias mới trong CHÍNH batch này, ngừng active.
    UPDATE chạy SAU khi alias mới đã insert (FK superseded_by trỏ tới nó).
    """
    with connection.cursor() as cursor:
        if images:
            # blobs trước, images sau — images có FK trỏ sang blobs.
            cursor.executemany(
                """
                INSERT INTO blobs (
                    content_sha256, kind, s3_bucket, s3_key,
                    size_bytes, mime, status, ingest_date
                ) VALUES (%s, 'image', %s, %s, %s, %s, 'active', %s)
                ON CONFLICT (content_sha256) DO NOTHING
                """,
                [
                    (
                        image.content_sha256,
                        image.s3_bucket,
                        image.s3_key,
                        image.size_bytes,
                        image.mime,
                        image.ingest_date,
                    )
                    for image in images
                ],
            )
            cursor.executemany(
                """
                INSERT INTO images (
                    content_sha256, width, height, channels,
                    phash64, exif, capture_ts
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (content_sha256) DO NOTHING
                """,
                [
                    (
                        image.content_sha256,
                        image.width,
                        image.height,
                        image.channels,
                        image.phash64,
                        Jsonb(image.exif),
                        image.capture_ts,
                    )
                    for image in images
                ],
            )
        if audio:
            cursor.executemany(
                """
                INSERT INTO blobs (
                    content_sha256, kind, s3_bucket, s3_key,
                    size_bytes, mime, status, ingest_date
                ) VALUES (%s, 'audio', %s, %s, %s, %s, 'active', %s)
                ON CONFLICT (content_sha256) DO NOTHING
                """,
                [
                    (row.content_sha256, row.s3_bucket, row.s3_key, row.size_bytes, row.mime, row.ingest_date)
                    for row in audio
                ],
            )
            cursor.executemany(
                """
                INSERT INTO audio (
                    content_sha256, duration_ms, sample_rate, channels, codec, bit_rate
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (content_sha256) DO NOTHING
                """,
                [
                    (row.content_sha256, row.duration_ms, row.sample_rate, row.channels, row.codec, row.bit_rate)
                    for row in audio
                ],
            )
        # image_aliases có trigger readiness FOR EACH STATEMENT quét lại cả
        # dataset; executemany chạy một statement mỗi dòng nên commit thành
        # O(n²) theo kích thước dataset. Một statement unnest cho cả lô.
        if aliases:
            cursor.execute(
                """
                INSERT INTO image_aliases (
                    alias_id, content_sha256, dataset_id, source_system,
                    original_name, original_path, landing_key, batch_id,
                    attrs, ingest_date
                )
                SELECT * FROM unnest(
                    %s::uuid[], %s::bytea[], %s::uuid[], %s::text[], %s::text[],
                    %s::text[], %s::text[], %s::text[], %s::jsonb[], %s::date[]
                )
                ON CONFLICT (dataset_id, landing_key) DO NOTHING
                """,
                (
                    [alias.alias_id for alias in aliases],
                    [alias.content_sha256 for alias in aliases],
                    [alias.dataset_id for alias in aliases],
                    [alias.source_system for alias in aliases],
                    [alias.original_name for alias in aliases],
                    [alias.original_path for alias in aliases],
                    [alias.landing_key for alias in aliases],
                    [alias.batch_id for alias in aliases],
                    [Jsonb(alias.attrs) for alias in aliases],
                    [alias.ingest_date for alias in aliases],
                ),
            )
        if supersede_pairs:
            cursor.execute(
                """
                UPDATE image_aliases a SET superseded_by = p.new_id
                FROM unnest(%s::uuid[], %s::uuid[]) AS p(old_id, new_id)
                WHERE a.alias_id = p.old_id
                """,
                ([old_id for old_id, _ in supersede_pairs], [new_id for _, new_id in supersede_pairs]),
            )
        if quarantined:
            cursor.executemany(
                """
                INSERT INTO ingest_quarantine (
                    batch_id, landing_key, original_name, reason, quarantine_key
                ) VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (batch_id, landing_key) DO NOTHING
                """,
                [
                    (
                        row.batch_id,
                        row.landing_key,
                        row.original_name,
                        row.reason,
                        row.quarantine_key,
                    )
                    for row in quarantined
                ],
            )
        if batch_items:
            cursor.executemany(
                """
                INSERT INTO ingest_batch_items (
                    batch_id, item_index, landing_key, original_name,
                    original_path, result_status, content_sha256,
                    alias_id, error, replaced_alias_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (batch_id, item_index) DO UPDATE SET
                    landing_key = excluded.landing_key,
                    original_name = excluded.original_name,
                    original_path = excluded.original_path,
                    result_status = excluded.result_status,
                    content_sha256 = excluded.content_sha256,
                    alias_id = excluded.alias_id,
                    error = excluded.error,
                    replaced_alias_id = excluded.replaced_alias_id
                """,
                [
                    (
                        batch_id,
                        item.item_index,
                        item.landing_key,
                        item.original_name,
                        item.original_path,
                        item.result_status,
                        item.content_sha256,
                        item.alias_id,
                        item.error,
                        item.replaced_alias_id,
                    )
                    for item in batch_items
                ],
            )
        cursor.execute(
            """
            UPDATE ingest_batches
            SET status = 'success',
                n_scanned = %s, n_new = %s, n_dup_in_batch = %s,
                n_dup_in_lake = %s, n_corrupt = %s,
                ended_at = clock_timestamp(), error_msg = NULL
            WHERE batch_id = %s
            """,
            (
                counters.n_scanned,
                counters.n_new,
                counters.n_dup_in_batch,
                counters.n_dup_in_lake,
                counters.n_corrupt,
                batch_id,
            ),
        )


def commit_batch(
    pool: ConnectionPool,
    batch_id: str,
    images: list[ImageRow],
    aliases: list[AliasRow],
    quarantined: list[QuarantineRow],
    batch_items: list[IngestBatchItemRow],
    counters: BatchCounters,
    supersede_pairs: list[tuple[UUID, UUID]] | None = None,
) -> None:
    with pool.connection() as connection:
        commit_batch_on_connection(
            connection, batch_id, images, aliases, quarantined, batch_items, counters, supersede_pairs
        )
