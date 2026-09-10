"""Hàng đợi upload — giới hạn tổng số /v1/uploads/direct chạy song song trên
toàn server (mọi uvicorn worker cộng lại) bằng một dòng đếm trong Postgres,
vì semaphore trong process không chia sẻ được giữa các worker process."""

from uuid import UUID

from psycopg_pool import ConnectionPool

from storage_api.errors import TooManyUploadsError

# Serialize kiểm tra+giành slot upload: SELECT count(*) rồi INSERT có điều kiện
# không tự loại trừ lẫn nhau giữa hai transaction chạy đồng thời (cả hai có
# thể cùng thấy count < max rồi cùng insert, vượt giới hạn trong khoảnh khắc
# race). pg_advisory_xact_lock serialize đoạn đó, tự nhả khi transaction kết
# thúc nên không cần unlock tay.
UPLOAD_SLOT_ADVISORY_LOCK = 731942818

_UPLOAD_SLOT_ORPHAN_AFTER = "10 minutes"


def acquire_upload_slot(pool: ConnectionPool, slot_id: UUID, max_concurrent: int) -> None:
    with pool.connection() as connection:
        # pg_advisory_xact_lock serialize toàn bộ khối này giữa mọi
        # transaction đồng thời (kể cả từ worker process khác) — không có
        # nó, hai request có thể cùng đọc count < max rồi cùng insert.
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (UPLOAD_SLOT_ADVISORY_LOCK,))
        # Dọn slot mồ côi trước khi đếm: process giữ slot có thể đã bị kill
        # (OOM, mất điện) mà không kịp release_upload_slot(). Không dọn thì
        # slot đó khoá một chỗ trống vĩnh viễn.
        connection.execute(
            "DELETE FROM upload_slots WHERE started_at < clock_timestamp() - %s::interval",
            (_UPLOAD_SLOT_ORPHAN_AFTER,),
        )
        row = connection.execute(
            """
            INSERT INTO upload_slots (slot_id)
            SELECT %s
            WHERE (SELECT count(*) FROM upload_slots) < %s
            RETURNING slot_id
            """,
            (slot_id, max_concurrent),
        ).fetchone()
    if row is None:
        raise TooManyUploadsError(
            f"server-wide upload concurrency limit reached: max={max_concurrent}"
        )


def release_upload_slot(pool: ConnectionPool, slot_id: UUID) -> None:
    with pool.connection() as connection:
        connection.execute("DELETE FROM upload_slots WHERE slot_id = %s", (slot_id,))
