"""PII scan runs (SEC-07) — quét ảnh của 1 dataset qua vision LLM tìm PII.

Đơn giản hơn prelabel_runs (db/prelabel.py) vì model OpenAI-chat-completions-
compatible trả kết quả ngay trong 1 HTTP call — không có khái niệm
session/poll phía provider, nên item không cần trạng thái "claimed" (đang
giữ chỗ chờ provider xử lý xong). Vẫn giữ FOR UPDATE SKIP LOCKED khi claim để
nhiều worker (nếu có) không xử lý trùng 1 ảnh.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

MAX_ITEM_RETRIES = 3

# hashtext của chuỗi cố định, không phải số nguyên tuỳ ý — tránh va chạm tình
# cờ với advisory lock khác trong codebase (prelabel-worker-loop, batch_id...).
WORKER_LOCK_KEY = "pii-scan-worker-loop"


def try_acquire_worker_lock(pool: ConnectionPool) -> Any | None:
    connection = pool.getconn()
    row = connection.execute(
        "SELECT pg_try_advisory_lock(hashtext(%s))", (WORKER_LOCK_KEY,)
    ).fetchone()
    connection.commit()
    if row and row[0]:
        return connection
    pool.putconn(connection)
    return None


def release_worker_lock(pool: ConnectionPool, connection: Any) -> None:
    connection.execute("SELECT pg_advisory_unlock(hashtext(%s))", (WORKER_LOCK_KEY,))
    connection.commit()
    pool.putconn(connection)


def create_scan_run(
    pool: ConnectionPool,
    run_id: UUID,
    dataset_id: UUID,
    created_by: UUID,
    images: list[tuple[str, str]],
) -> None:
    """images: list[(content_sha256_hex, original_name)]."""
    with pool.connection() as connection:
        connection.execute(
            """
            INSERT INTO pii_scan_runs (run_id, dataset_id, status, n_total, created_by)
            VALUES (%s, %s, 'pending', %s, %s)
            """,
            (run_id, dataset_id, len(images), created_by),
        )
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO pii_scan_run_items (run_id, content_sha256, original_name)
                VALUES (%s, %s, %s)
                """,
                [(run_id, content_sha256, original_name) for content_sha256, original_name in images],
            )


# created_by là UUID (FK users), nhưng response model trả display_name như
# mọi response khác trong hệ thống (owner, added_by dataset_members...) —
# JOIN thay vì để client tự resolve UUID.
_RUN_COLUMNS = """
    r.run_id, r.dataset_id, r.status, r.n_total, r.n_done, r.n_failed,
    r.n_flagged, r.error_msg, u.display_name AS created_by,
    r.created_at, r.updated_at
"""


def active_scan_run_for_dataset(pool: ConnectionPool, dataset_id: UUID) -> dict[str, Any] | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                f"""
                SELECT {_RUN_COLUMNS} FROM pii_scan_runs r JOIN users u ON u.user_id = r.created_by
                WHERE r.dataset_id = %s AND r.status IN ('pending', 'running')
                ORDER BY r.created_at DESC
                LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()


def scan_run(pool: ConnectionPool, run_id: UUID) -> dict[str, Any] | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                f"""
                SELECT {_RUN_COLUMNS} FROM pii_scan_runs r JOIN users u ON u.user_id = r.created_by
                WHERE r.run_id = %s
                """,
                (run_id,),
            ).fetchone()


def scan_runs(pool: ConnectionPool, dataset_id: UUID) -> list[dict[str, Any]]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                f"""
                SELECT {_RUN_COLUMNS} FROM pii_scan_runs r JOIN users u ON u.user_id = r.created_by
                WHERE r.dataset_id = %s ORDER BY r.created_at DESC
                """,
                (dataset_id,),
            ).fetchall()


def latest_scan_result(pool: ConnectionPool, dataset_id: UUID) -> dict[str, Any] | None:
    """Run 'done' gần nhất — tab Metadata hiển thị kết quả này mặc định, chỉ
    query lại chi tiết item khi người dùng bấm xem thêm."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                f"""
                SELECT {_RUN_COLUMNS} FROM pii_scan_runs r JOIN users u ON u.user_id = r.created_by
                WHERE r.dataset_id = %s AND r.status = 'done'
                ORDER BY r.created_at DESC
                LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()


def claim_next_running_scan_run(pool: ConnectionPool) -> dict[str, Any] | None:
    """1 run duy nhất tại 1 thời điểm cho cả server, cùng đơn giản hoá như
    prelabel — đủ cho hệ nội bộ, không cần lập lịch công bằng giữa dataset."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """
                SELECT run_id FROM pii_scan_runs
                WHERE status IN ('pending', 'running')
                ORDER BY created_at ASC
                LIMIT 1
                """
            ).fetchone()
            if row is None:
                return None
            cursor.execute(
                """
                UPDATE pii_scan_runs SET status = 'running', updated_at = clock_timestamp()
                WHERE run_id = %s AND status = 'pending'
                """,
                (row["run_id"],),
            )
            return cursor.execute(
                "SELECT * FROM pii_scan_runs WHERE run_id = %s", (row["run_id"],)
            ).fetchone()


def claim_scan_items(pool: ConnectionPool, run_id: UUID, limit: int) -> list[dict[str, Any]]:
    """Không có trạng thái 'claimed' trung gian: mỗi item xử lý xong NGAY
    trong 1 tick (submit + nhận kết quả là 1 HTTP call đồng bộ), nên claim ở
    đây lấy thẳng 'pending' rồi giao cho ThreadPoolExecutor, item nào lỗi tự
    quay lại 'pending' qua mark_scan_item_failed() để tick sau nhặt lại — dùng
    FOR UPDATE SKIP LOCKED phòng trường hợp có >1 worker (nhiều instance
    storage_api) dù chỉ 1 instance thắng advisory lock tại 1 thời điểm."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                WITH claimed AS (
                    SELECT content_sha256
                    FROM pii_scan_run_items
                    WHERE run_id = %s AND status = 'pending'
                      AND EXISTS (
                          SELECT 1 FROM pii_scan_runs run
                          WHERE run.run_id = pii_scan_run_items.run_id
                            AND run.status IN ('pending', 'running')
                      )
                    ORDER BY content_sha256
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                )
                SELECT run_id, content_sha256, original_name, retry_count
                FROM pii_scan_run_items
                WHERE run_id = %s AND content_sha256 IN (SELECT content_sha256 FROM claimed)
                """,
                (run_id, limit, run_id),
            ).fetchall()


def cancel_scan_run(pool: ConnectionPool, run_id: UUID, cancelled_by: str) -> None:
    """Không có session phía provider để huỷ (chat completions là 1 call
    đồng bộ) — chỉ cần đổi status; item đang bay dở trong ThreadPoolExecutor
    tự kiểm lại status trước khi ghi kết quả, xem pii_scan_worker.py."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            run = cursor.execute(
                "SELECT status FROM pii_scan_runs WHERE run_id = %s FOR UPDATE", (run_id,)
            ).fetchone()
            if run is None:
                return None
            if run["status"] in {"done", "failed"}:
                raise ValueError(
                    f"pii scan run is already terminal: run_id={run_id!s}, status={run['status']!r}"
                )
            if run["status"] == "cancelled":
                return None
            cursor.execute(
                """
                UPDATE pii_scan_runs
                SET status = 'cancelled', error_msg = %s, updated_at = clock_timestamp()
                WHERE run_id = %s
                """,
                (f"cancelled by {cancelled_by}", run_id),
            )
            cursor.execute(
                """
                UPDATE pii_scan_run_items
                SET status = 'cancelled', error_msg = 'cancelled by user'
                WHERE run_id = %s AND status = 'pending'
                """,
                (run_id,),
            )
    return None


def mark_scan_item_done(
    pool: ConnectionPool, run_id: UUID, content_sha256: str, has_pii: bool, detail: dict[str, Any]
) -> None:
    with pool.connection() as connection:
        completed = connection.execute(
            """
            UPDATE pii_scan_run_items item
            SET status = 'done', completed_at = clock_timestamp(),
                has_pii = %s, detail = %s
            WHERE item.run_id = %s AND item.content_sha256 = %s AND item.status = 'pending'
              AND EXISTS (
                  SELECT 1 FROM pii_scan_runs run
                  WHERE run.run_id = item.run_id AND run.status IN ('pending', 'running')
              )
            RETURNING item.content_sha256
            """,
            (has_pii, Jsonb(detail), run_id, content_sha256),
        ).fetchone()
        if completed is None:
            return
        connection.execute(
            """
            UPDATE pii_scan_runs
            SET n_done = n_done + 1, n_flagged = n_flagged + %s, updated_at = clock_timestamp()
            WHERE run_id = %s
            """,
            (1 if has_pii else 0, run_id),
        )


def mark_scan_item_failed(pool: ConnectionPool, run_id: UUID, content_sha256: str, error: str) -> None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """
                UPDATE pii_scan_run_items
                SET retry_count = retry_count + 1, error_msg = %s
                WHERE run_id = %s AND content_sha256 = %s AND status = 'pending'
                  AND EXISTS (
                      SELECT 1 FROM pii_scan_runs run
                      WHERE run.run_id = pii_scan_run_items.run_id
                        AND run.status IN ('pending', 'running')
                  )
                RETURNING retry_count
                """,
                (error[:2000], run_id, content_sha256),
            ).fetchone()
            if row is None:
                return
            if row["retry_count"] < MAX_ITEM_RETRIES:
                return  # giữ 'pending' — tick sau tự nhặt lại
            cursor.execute(
                """
                UPDATE pii_scan_run_items SET status = 'failed'
                WHERE run_id = %s AND content_sha256 = %s
                """,
                (run_id, content_sha256),
            )
            connection.execute(
                """
                UPDATE pii_scan_runs
                SET n_failed = n_failed + 1, updated_at = clock_timestamp()
                WHERE run_id = %s
                """,
                (run_id,),
            )


def scan_run_fully_resolved(pool: ConnectionPool, run_id: UUID) -> bool:
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT count(*) FILTER (WHERE status = 'pending') FROM pii_scan_run_items WHERE run_id = %s",
            (run_id,),
        ).fetchone()
        return bool(row) and row[0] == 0


def finish_scan_run(pool: ConnectionPool, run_id: UUID, status: str, error_msg: str | None) -> None:
    with pool.connection() as connection:
        connection.execute(
            """
            UPDATE pii_scan_runs
            SET status = %s, error_msg = %s, updated_at = clock_timestamp()
            WHERE run_id = %s AND status IN ('pending', 'running')
            """,
            (status, error_msg, run_id),
        )


def scan_run_items(pool: ConnectionPool, run_id: UUID) -> list[dict[str, Any]]:
    """Chi tiết từng ảnh của 1 run — UI hiển thị khi người dùng mở rộng xem
    danh sách ảnh bị gắn cờ."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT content_sha256, original_name, status, has_pii, detail, error_msg
                FROM pii_scan_run_items
                WHERE run_id = %s
                ORDER BY has_pii DESC NULLS LAST, original_name
                """,
                (run_id,),
            ).fetchall()
