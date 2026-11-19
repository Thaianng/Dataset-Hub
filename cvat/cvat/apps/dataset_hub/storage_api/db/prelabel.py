"""Persist endpoint prelabel runs and independently claimable image items.

Claims use row locks and expire after a worker interruption.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import JsonValue

from storage_api.errors import ConflictError
from storage_api.models import (
    PrelabelEndpointConfig, PrelabelFailure, PrelabelFailuresResponse, PrelabelResultItem,
    PrelabelResultsResponse, PrelabelRunResponse,
)

MAX_ITEM_RETRIES = 3

# Lock cố định cho vòng đời worker loop, không theo run_id cụ thể — chỉ 1
# instance storage_api tại một thời điểm được thực sự claim/finalize run,
# an toàn khi scale nhiều instance sau này (mỗi instance tự spawn 1 thread
# nền, xem storage_api/prelabel_worker.py). hashtext của 1 chuỗi cố định thay
# vì số nguyên tuỳ ý, để không va chạm tình cờ với các advisory lock khác
# trong codebase (batch_id, upload slot...).
WORKER_LOCK_KEY = "prelabel-worker-loop"


def try_acquire_worker_lock(pool: ConnectionPool) -> Any | None:
    """Non-blocking. Trả về 1 connection giữ session-level advisory lock nếu
    thắng, None nếu instance khác đang giữ. Connection PHẢI được giữ mở suốt
    vòng đời thread worker (không trả lại pool) — gọi release_worker_lock()
    khi thread dừng.

    commit() sau mỗi câu lệnh: psycopg mở transaction ngầm ở lần execute đầu
    (autocommit=False mặc định), pool.putconn() trên connection còn dở
    transaction tự rollback và log warning — vô hại nhưng không sạch."""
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


def create_prelabel_run(
    pool: ConnectionPool,
    run_id: UUID,
    dataset_id: UUID,
    created_by: str,
    images: list[tuple[str, str, int, int]],
    endpoint_config: dict[str, JsonValue],
    preview_id: UUID,
) -> UUID:
    """images: list[(content_sha256_hex, original_name, width, height)]."""
    with pool.connection() as connection:
        connection.execute("SELECT dataset_id FROM datasets WHERE dataset_id=%s FOR UPDATE", (dataset_id,)).fetchone()
        existing = connection.execute("SELECT run_id FROM prelabel_runs WHERE preview_id=%s", (preview_id,)).fetchone()
        if existing is not None:
            return existing[0]
        active = connection.execute(
            "SELECT run_id FROM prelabel_runs WHERE dataset_id=%s AND status IN ('pending','running','paused','merging')",
            (dataset_id,),
        ).fetchone()
        if active is not None:
            raise ConflictError(f"Dataset already has an active prelabel run: dataset_id={dataset_id}, run_id={active[0]}")
        connection.execute(
            """
            INSERT INTO prelabel_runs (run_id, dataset_id, status, n_total, created_by, endpoint_config, preview_id)
            VALUES (%s, %s, 'pending', %s, %s, %s, %s)
            """,
            (run_id, dataset_id, len(images), created_by, Jsonb(endpoint_config), preview_id),
        )
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO prelabel_run_items
                    (run_id, content_sha256, original_name, width, height)
                VALUES (%s, %s, %s, %s, %s)
                """,
                [
                    (run_id, content_sha256, original_name, width, height)
                    for content_sha256, original_name, width, height in images
                ],
            )
    return run_id


def active_prelabel_run_for_dataset(pool: ConnectionPool, dataset_id: UUID) -> dict[str, Any] | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT * FROM prelabel_runs
                WHERE dataset_id = %s AND status IN ('pending', 'running', 'paused', 'merging')
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()


def create_prelabel_retry(
    pool: ConnectionPool, source_run_id: UUID, run_id: UUID, created_by: str,
    config: PrelabelEndpointConfig, preview_id: UUID, preview_hash: str,
) -> UUID:
    """Retry active failed images with a reviewed config, reusing completed results and preserving the source run."""
    with pool.connection() as connection:
        connection.execute(
            "SELECT dataset_id FROM datasets WHERE dataset_id=(SELECT dataset_id FROM prelabel_runs WHERE run_id=%s) FOR UPDATE",
            (source_run_id,),
        ).fetchone()
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute("SELECT * FROM prelabel_runs WHERE run_id=%s FOR UPDATE", (source_run_id,)).fetchone()
            if row is None:
                raise ConflictError(f"Prelabel source run no longer exists: run_id={source_run_id}")
            source = PrelabelRunResponse.model_validate(row)
        if source.status not in {"done", "failed"}:
            raise ConflictError(f"Finish the source run before retrying failed images: run_id={source_run_id}, status={source.status}")
        if source.endpoint_config is None or source.endpoint_config.task != config.task:
            raise ConflictError(f"Retry must use the source task: run_id={source_run_id}, task={config.task}")
        previous = connection.execute(
            "SELECT run_id,retry_of_run_id FROM prelabel_runs WHERE preview_id=%s", (preview_id,),
        ).fetchone()
        if previous is not None:
            if previous[1] != source_run_id:
                raise ConflictError(f"Preview was used by another Prelabel run: preview_id={preview_id}")
            return previous[0]
        active = connection.execute(
            "SELECT run_id FROM prelabel_runs WHERE dataset_id=%s AND status IN ('pending','running','paused','merging')",
            (source.dataset_id,),
        ).fetchone()
        if active is not None:
            raise ConflictError(f"Dataset already has an active Prelabel run: dataset_id={source.dataset_id}, run_id={active[0]}")
        sample = connection.execute(
            "SELECT 1 FROM prelabel_run_items WHERE run_id=%s AND content_sha256=%s AND status='failed'",
            (source_run_id, preview_hash),
        ).fetchone()
        if sample is None:
            raise ConflictError(f"Preview an image that failed in the source run: run_id={source_run_id}, content_sha256={preview_hash}")
        connection.execute(
            "INSERT INTO prelabel_runs(run_id,dataset_id,created_by,endpoint_config,preview_id,retry_of_run_id) "
            "VALUES(%s,%s,%s,%s,%s,%s)",
            (run_id, source.dataset_id, created_by, Jsonb(config.model_dump(mode="json")), preview_id, source_run_id),
        )
        counts = connection.execute(
            """
            WITH copied AS (
                INSERT INTO prelabel_run_items
                    (run_id,content_sha256,original_name,width,height,status,retry_count,completed_at,result_landing_key)
                SELECT %s,item.content_sha256,item.original_name,item.width,item.height,
                    CASE WHEN item.status='failed' THEN 'pending' ELSE 'done' END,
                    CASE WHEN item.status='failed' THEN 0 ELSE item.retry_count END,
                    CASE WHEN item.status='done' THEN item.completed_at END,
                    CASE WHEN item.status='done' THEN item.result_landing_key END
                FROM prelabel_run_items item
                JOIN blobs b ON b.content_sha256=decode(item.content_sha256,'hex')
                WHERE item.run_id=%s AND item.status IN ('done','failed') AND b.kind='image' AND b.status='active'
                  AND EXISTS (
                      SELECT 1 FROM image_aliases a WHERE a.dataset_id=%s
                        AND a.content_sha256=b.content_sha256 AND a.superseded_by IS NULL AND a.discarded_at IS NULL
                  )
                RETURNING content_sha256,status
            )
            SELECT count(*),count(*) FILTER (WHERE status='done'),
                count(*) FILTER (WHERE status='pending' AND content_sha256=%s) FROM copied
            """, (run_id, source_run_id, source.dataset_id, preview_hash),
        ).fetchone()
        if counts[0] == counts[1] or counts[2] != 1:
            raise ConflictError(f"No eligible failed preview image remains in Live: run_id={source_run_id}, content_sha256={preview_hash}")
        connection.execute("UPDATE prelabel_runs SET n_total=%s,n_done=%s WHERE run_id=%s", (counts[0], counts[1], run_id))
    return run_id


def prelabel_run(pool: ConnectionPool, run_id: UUID) -> dict[str, Any] | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT * FROM prelabel_runs WHERE run_id = %s", (run_id,)
            ).fetchone()


def prelabel_runs(pool: ConnectionPool, dataset_id: UUID) -> list[dict[str, Any]]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT * FROM prelabel_runs WHERE dataset_id = %s ORDER BY created_at DESC",
                (dataset_id,),
            ).fetchall()


def failed_prelabel_items(
    pool: ConnectionPool, run_id: UUID, limit: int, offset: int,
) -> PrelabelFailuresResponse:
    """Read terminal image failures without mixing retries or cancelled work into the list."""
    with pool.connection() as connection:
        total = connection.execute(
            "SELECT count(*) FROM prelabel_run_items WHERE run_id=%s AND status='failed'", (run_id,),
        ).fetchone()[0]
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                "SELECT content_sha256,original_name,retry_count,error_msg,failed_at "
                "FROM prelabel_run_items WHERE run_id=%s AND status='failed' "
                "ORDER BY content_sha256 LIMIT %s OFFSET %s", (run_id, limit, offset),
            ).fetchall()
    return PrelabelFailuresResponse(total=total, items=[PrelabelFailure.model_validate(row) for row in rows])


def completed_prelabel_items(
    pool: ConnectionPool, run_id: UUID, limit: int, offset: int,
) -> PrelabelResultsResponse:
    """List persisted per-image results without waiting for the immutable version."""
    with pool.connection() as connection:
        total = connection.execute(
            "SELECT count(*) FROM prelabel_run_items WHERE run_id=%s AND status='done'", (run_id,),
        ).fetchone()[0]
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                "SELECT content_sha256,original_name,width,height,completed_at FROM prelabel_run_items "
                "WHERE run_id=%s AND status='done' ORDER BY content_sha256 LIMIT %s OFFSET %s", (run_id, limit, offset),
            ).fetchall()
    return PrelabelResultsResponse(total=total, items=[PrelabelResultItem.model_validate(row) for row in rows])


def completed_prelabel_result_key(pool: ConnectionPool, run_id: UUID, content_sha256: str) -> str | None:
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT result_landing_key FROM prelabel_run_items WHERE run_id=%s AND content_sha256=%s AND status='done'",
            (run_id, content_sha256),
        ).fetchone()
    if row is None:
        return None
    if row[0] is None:
        raise ValueError(f"Completed Prelabel image has no stored result: run_id={run_id}, content_sha256={content_sha256}")
    return row[0]


def claim_next_running_prelabel_run(pool: ConnectionPool) -> dict[str, Any] | None:
    """1 run duy nhất tại 1 thời điểm cho cả server — chỉ nhặt run cũ nhất
    chưa xong, không tranh concurrency budget giữa nhiều dataset song song
    (đơn giản hoá có chủ đích, đủ cho hệ nội bộ). Đưa 'pending' -> 'running'
    ngay khi nhặt để trạng thái phản ánh đúng UI, kể cả trước khi item nào
    được claim."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """
                SELECT run_id FROM prelabel_runs
                WHERE status IN ('pending', 'running', 'merging')
                ORDER BY created_at ASC
                LIMIT 1
                """
            ).fetchone()
            if row is None:
                return None
            cursor.execute(
                """
                UPDATE prelabel_runs SET status = 'running', updated_at = clock_timestamp()
                WHERE run_id = %s AND status = 'pending'
                """,
                (row["run_id"],),
            )
            return cursor.execute(
                "SELECT * FROM prelabel_runs WHERE run_id = %s", (row["run_id"],)
            ).fetchone()


def claim_prelabel_items(
    pool: ConnectionPool, run_id: UUID, limit: int, claim_timeout_seconds: float
) -> list[dict[str, Any]]:
    """Claim pending images or reclaim images abandoned by an interrupted worker."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                WITH claimed AS (
                    SELECT content_sha256
                    FROM prelabel_run_items
                    WHERE run_id = %s
                      AND EXISTS (
                          SELECT 1 FROM prelabel_runs run
                          WHERE run.run_id = prelabel_run_items.run_id
                            AND run.status IN ('pending', 'running')
                      )
                      AND (
                          status = 'pending'
                          OR (status = 'claimed' AND claimed_at < clock_timestamp() - (%s * interval '1 second'))
                      )
                    ORDER BY content_sha256
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE prelabel_run_items target
                SET status = 'claimed', claimed_at = clock_timestamp()
                FROM claimed
                WHERE target.run_id = %s AND target.content_sha256 = claimed.content_sha256
                RETURNING target.run_id, target.content_sha256, target.original_name,
                          target.width, target.height, target.retry_count, target.error_msg
                """,
                (run_id, claim_timeout_seconds, limit, run_id),
            ).fetchall()


def cancel_prelabel_run(pool: ConnectionPool, run_id: UUID, cancelled_by: str) -> bool:
    """Atomically stop claims and discard any late results."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            run = cursor.execute(
                "SELECT status FROM prelabel_runs WHERE run_id = %s FOR UPDATE", (run_id,)
            ).fetchone()
            if run is None:
                return False
            if run["status"] in {"done", "failed", "merging"}:
                raise ValueError(f"prelabel run is already terminal: run_id={run_id!s}, status={run['status']!r}")
            if run["status"] != "cancelled":
                cursor.execute(
                    """
                    UPDATE prelabel_runs
                    SET status = 'cancelled', error_msg = %s, updated_at = clock_timestamp()
                    WHERE run_id = %s
                    """,
                    (f"cancelled by {cancelled_by}", run_id),
                )
                cursor.execute(
                    """
                    UPDATE prelabel_run_items
                    SET status = 'cancelled', failed_at = clock_timestamp(),
                        error_msg = 'cancelled by user'
                    WHERE run_id = %s AND status IN ('pending', 'claimed')
                    """,
                    (run_id,),
                )
            return True


def pause_prelabel_run(pool: ConnectionPool, run_id: UUID) -> bool:
    """Stop new claims while allowing already claimed provider requests to finish."""
    with pool.connection() as connection:
        row = connection.execute(
            """
            UPDATE prelabel_runs
            SET status = 'paused', updated_at = clock_timestamp()
            WHERE run_id = %s AND status IN ('pending', 'running')
            RETURNING run_id
            """,
            (run_id,),
        ).fetchone()
        return row is not None


def resume_prelabel_run(pool: ConnectionPool, run_id: UUID) -> bool:
    with pool.connection() as connection:
        connection.execute(
            "SELECT dataset_id FROM datasets WHERE dataset_id=(SELECT dataset_id FROM prelabel_runs WHERE run_id=%s) FOR UPDATE",
            (run_id,),
        ).fetchone()
        row = connection.execute(
            """
            UPDATE prelabel_runs run
            SET status = CASE WHEN status='paused' THEN 'running' ELSE 'merging' END,
                error_msg = CASE WHEN status='paused' THEN error_msg ELSE NULL END,
                updated_at = clock_timestamp()
            WHERE run_id = %s AND (
                status = 'paused' OR (
                    status = 'failed' AND dataset_version IS NULL AND endpoint_config IS NOT NULL
                    AND n_done > 0 AND n_done + n_failed = n_total
                    AND (SELECT count(*) FROM prelabel_run_items item WHERE item.run_id=run.run_id
                         AND item.status='done' AND item.result_landing_key IS NOT NULL) = n_done
                    AND NOT EXISTS (
                        SELECT 1 FROM prelabel_run_items item WHERE item.run_id=run.run_id
                        AND item.status NOT IN ('done','failed')
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM prelabel_runs other WHERE other.dataset_id=run.dataset_id
                        AND other.status IN ('pending','running','paused','merging')
                    )
                )
            )
            RETURNING run_id
            """,
            (run_id,),
        ).fetchone()
        return row is not None


def save_prelabel_annotation_batches(pool: ConnectionPool, run_id: UUID, batch_ids: list[UUID]) -> None:
    with pool.connection() as connection:
        row = connection.execute("""
            UPDATE prelabel_runs
            SET annotation_set_id=%s, annotation_set_ids=%s, updated_at=clock_timestamp()
            WHERE run_id=%s AND status IN ('merging','failed') AND annotation_set_id IS NULL
              AND dataset_version IS NULL AND n_done > 0 AND n_done + n_failed = n_total
              AND (status='merging' OR NOT EXISTS (
                  SELECT 1 FROM prelabel_runs other WHERE other.dataset_id=prelabel_runs.dataset_id
                  AND other.status IN ('pending','running','paused','merging')
              ))
            RETURNING run_id
        """, (batch_ids[0], batch_ids, run_id)).fetchone()
        if row is None:
            raise ConflictError(f"Cannot attach annotation batches to prelabel run: run_id={run_id}")


def link_prelabel_release(pool: ConnectionPool, run_id: UUID, dataset_version: str) -> bool:
    """Link the immutable version and expose its completed annotation batches together."""
    with pool.connection() as connection:
        row = connection.execute(
            """
            UPDATE prelabel_runs
            SET dataset_version = %s, updated_at = clock_timestamp(),
                status = CASE WHEN status='failed' THEN 'done' ELSE status END
            WHERE run_id = %s AND annotation_set_id IS NOT NULL
              AND (status IN ('done','merging') OR (status='failed' AND annotation_set_ids IS NOT NULL))
              AND (dataset_version IS NULL OR dataset_version = %s)
            RETURNING dataset_id, annotation_set_ids
            """,
            (dataset_version, run_id, dataset_version),
        ).fetchone()
        if row is None:
            return False
        dataset_id, batch_ids = row
        if batch_ids:
            connection.execute("""
                UPDATE annotation_sets
                SET discarded_at=NULL, metadata=metadata - 'prelabel_staged'
                WHERE dataset_id=%s AND source_system='idp-prelabel'
                  AND metadata->>'prelabel_staged'='true' AND metadata->>'prelabel_run_id'=%s
                  AND (annotation_set_id=ANY(%s) OR annotation_set_id IN (
                      SELECT supersedes FROM annotation_sets WHERE annotation_set_id=ANY(%s)
                  ))
            """, (dataset_id, str(run_id), batch_ids, batch_ids))
        return True


def mark_prelabel_item_done(
    pool: ConnectionPool, run_id: UUID, content_sha256: str, result_landing_key: str
) -> None:
    with pool.connection() as connection:
        completed = connection.execute(
            """
            UPDATE prelabel_run_items item
            SET status = 'done', completed_at = clock_timestamp(),
                result_landing_key = %s, error_msg = NULL
            WHERE item.run_id = %s AND item.content_sha256 = %s AND item.status = 'claimed'
              AND EXISTS (
                  SELECT 1 FROM prelabel_runs run
                  WHERE run.run_id = item.run_id AND run.status IN ('pending', 'running', 'paused')
              )
            RETURNING item.content_sha256
            """,
            (result_landing_key, run_id, content_sha256),
        ).fetchone()
        if completed is None:
            return
        connection.execute(
            """
            UPDATE prelabel_runs
            SET n_done = n_done + 1, updated_at = clock_timestamp()
            WHERE run_id = %s
            """,
            (run_id,),
        )


def mark_prelabel_item_failed(pool: ConnectionPool, run_id: UUID, content_sha256: str, error: str) -> None:
    """retry_count < MAX_ITEM_RETRIES -> đưa lại 'pending' để claim vòng sau.
    Ngược lại giữ 'failed' vĩnh viễn, không chặn ảnh khác/cả run."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """
                UPDATE prelabel_run_items
                SET retry_count = retry_count + 1, error_msg = %s
                WHERE run_id = %s AND content_sha256 = %s AND status = 'claimed'
                  AND EXISTS (
                      SELECT 1 FROM prelabel_runs run
                      WHERE run.run_id = prelabel_run_items.run_id
                        AND run.status IN ('pending', 'running', 'paused')
                  )
                RETURNING retry_count
                """,
                (error[:2000], run_id, content_sha256),
            ).fetchone()
            if row is None:
                return
            retryable = row is not None and row["retry_count"] < MAX_ITEM_RETRIES
            if retryable:
                cursor.execute(
                    """
                    UPDATE prelabel_run_items
                    SET status = 'pending', claimed_at = NULL
                    WHERE run_id = %s AND content_sha256 = %s
                    """,
                    (run_id, content_sha256),
                )
            else:
                cursor.execute(
                    """
                    UPDATE prelabel_run_items
                    SET status = 'failed', failed_at = clock_timestamp()
                    WHERE run_id = %s AND content_sha256 = %s
                    """,
                    (run_id, content_sha256),
                )
                connection.execute(
                    """
                    UPDATE prelabel_runs
                    SET n_failed = n_failed + 1, updated_at = clock_timestamp()
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )


def prelabel_run_fully_resolved(pool: ConnectionPool, run_id: UUID) -> bool:
    with pool.connection() as connection:
        row = connection.execute(
            """
            SELECT count(*) FILTER (WHERE status IN ('pending', 'claimed')) AS unresolved
            FROM prelabel_run_items WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
        return bool(row) and row[0] == 0


def done_prelabel_items(pool: ConnectionPool, run_id: UUID) -> list[dict[str, Any]]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT content_sha256, original_name, width, height, result_landing_key
                FROM prelabel_run_items
                WHERE run_id = %s AND status = 'done'
                ORDER BY content_sha256
                """,
                (run_id,),
            ).fetchall()


def finish_prelabel_run(
    pool: ConnectionPool,
    run_id: UUID,
    status: str,
    annotation_set_id: UUID | None,
    dataset_version: str | None,
    error_msg: str | None,
) -> None:
    with pool.connection() as connection:
        connection.execute(
            """
            UPDATE prelabel_runs
            SET status = %s, annotation_set_id = %s, dataset_version = %s,
                error_msg = %s, updated_at = clock_timestamp()
            WHERE run_id = %s
            """,
            (status, annotation_set_id, dataset_version, error_msg, run_id),
        )


def mark_prelabel_run_merging(pool: ConnectionPool, run_id: UUID) -> bool:
    with pool.connection() as connection:
        row = connection.execute(
            """
            UPDATE prelabel_runs SET status = 'merging', updated_at = clock_timestamp()
            WHERE run_id = %s AND status IN ('running', 'merging')
            RETURNING run_id
            """,
            (run_id,),
        ).fetchone()
        return row is not None
