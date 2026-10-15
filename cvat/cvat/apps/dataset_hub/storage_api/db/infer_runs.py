"""Batch inference runs: one row per image, claimed one at a time by priority.

Same claim/retry shape as db/prelabel.py, but items are claimed singly across all running
runs so an image someone is looking at (higher priority) starts at the next free slot.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

MAX_ITEM_RETRIES = 3
# Longer than the endpoint timeout (600 s): a claim this old belongs to a process that died.
CLAIM_TIMEOUT_SECONDS = 900
# A removed image (also taken out of the dataset) is never run and never saved.
OPEN = "item.status IN ('pending', 'claimed') AND item.review_status <> 'removed'"
COUNTS = """
    count(*) FILTER (WHERE item.review_status <> 'removed') AS n_total_items,
    count(*) FILTER (WHERE item.status = 'done' AND item.review_status <> 'removed') AS n_done,
    count(*) FILTER (WHERE item.status = 'failed' AND item.review_status <> 'removed') AS n_failed,
    count(*) FILTER (WHERE item.truncated AND item.review_status <> 'removed') AS n_truncated,
    count(*) FILTER (WHERE item.review_status = 'verified') AS n_verified,
    count(*) FILTER (WHERE item.review_status = 'verified' AND item.saved_at >= item.reviewed_at) AS n_saved
"""
SAVED = "(item.review_status = 'verified' AND item.saved_at IS NOT NULL AND item.saved_at >= item.reviewed_at)"
UNSAVED = "item.review_status = 'verified' AND (item.saved_at IS NULL OR item.saved_at < item.reviewed_at)"
# A failed save is retried after a minute; a claim this old belongs to a process that died.
SYNC_TIMEOUT_SECONDS = 900
SYNC_RETRY_SECONDS = 60


def try_acquire_slot(pool: ConnectionPool, slot: int) -> Any | None:
    """Session advisory lock per worker slot, so INFER_CONCURRENCY holds across all processes."""
    connection = pool.getconn()
    row = connection.execute("SELECT pg_try_advisory_lock(hashtext(%s))", (f"infer-worker-{slot}",)).fetchone()
    connection.commit()
    if row and row[0]:
        return connection
    pool.putconn(connection)
    return None


def create_run(pool: ConnectionPool, run: dict[str, Any], images: list[tuple[str, str, int, int]]) -> None:
    with pool.connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO infer_runs (run_id, dataset_id, status, preset, endpoint_url, model, task, prompt, max_tokens,
                   n_total, created_by)
               VALUES (%(run_id)s, %(dataset_id)s, 'running', %(preset)s, %(endpoint_url)s, %(model)s, %(task)s, %(prompt)s,
                   %(max_tokens)s, %(n_total)s, %(created_by)s)""",
            {**run, "n_total": len(images)},
        )
        cursor.execute(
            """INSERT INTO infer_run_items (run_id, content_sha256, original_name, width, height)
               SELECT %s, * FROM unnest(%s::text[], %s::text[], %s::int[], %s::int[])""",
            (run["run_id"], *map(list, zip(*images, strict=True))),
        )


def list_runs(pool: ConnectionPool, dataset_id: UUID | None, limit: int = 20) -> list[dict[str, Any]]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"""SELECT run.*, {COUNTS} FROM infer_runs run JOIN infer_run_items item USING (run_id)
                WHERE %(dataset)s::uuid IS NULL OR run.dataset_id = %(dataset)s
                GROUP BY run.run_id ORDER BY run.created_at DESC LIMIT %(limit)s""",
            {"dataset": dataset_id, "limit": limit},
        ).fetchall()


def get_run(pool: ConnectionPool, run_id: UUID) -> dict[str, Any] | None:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"""SELECT run.*, {COUNTS} FROM infer_runs run JOIN infer_run_items item USING (run_id)
                WHERE run.run_id = %s GROUP BY run.run_id""",
            (run_id,),
        ).fetchone()


def list_items(pool: ConnectionPool, run_id: UUID) -> list[dict[str, Any]]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"""SELECT content_sha256, original_name, width, height, status, truncated, elapsed_ms, error_msg, review_status,
                      edited_regions IS NOT NULL AS edited, {SAVED} AS saved,
                      jsonb_array_length(coalesce(edited_regions, regions)) AS n_regions
               FROM infer_run_items item WHERE run_id = %s ORDER BY original_name, content_sha256""",
            (run_id,),
        ).fetchall()


def get_item(pool: ConnectionPool, run_id: UUID, content_sha256: str) -> dict[str, Any] | None:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"SELECT item.*, {SAVED} AS saved FROM infer_run_items item WHERE run_id = %s AND content_sha256 = %s",
            (run_id, content_sha256),
        ).fetchone()


def prioritize_item(pool: ConnectionPool, run_id: UUID, content_sha256: str) -> None:
    with pool.connection() as connection:
        connection.execute(
            """UPDATE infer_run_items SET priority = (extract(epoch FROM clock_timestamp()) * 1000)::bigint
               WHERE run_id = %s AND content_sha256 = %s AND status = 'pending'""",
            (run_id, content_sha256),
        )


def claim_item(pool: ConnectionPool) -> dict[str, Any] | None:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"""WITH next AS (
                    SELECT item.run_id, item.content_sha256
                    FROM infer_run_items item JOIN infer_runs run USING (run_id)
                    WHERE run.status = 'running' AND item.review_status <> 'removed' AND (item.status = 'pending'
                        OR (item.status = 'claimed' AND item.claimed_at < clock_timestamp() - %s * interval '1 second'))
                    ORDER BY item.priority DESC, run.created_at, item.original_name, item.content_sha256
                    LIMIT 1 FOR UPDATE OF item SKIP LOCKED)
                UPDATE infer_run_items target SET status = 'claimed', claimed_at = clock_timestamp()
                FROM next WHERE target.run_id = next.run_id AND target.content_sha256 = next.content_sha256
                RETURNING target.run_id, target.content_sha256, target.original_name""",
            (CLAIM_TIMEOUT_SECONDS,),
        ).fetchone()


def mark_item_done(pool: ConnectionPool, run_id: UUID, content_sha256: str, raw_text: str,
                   regions: list[dict[str, Any]], truncated: bool, elapsed_ms: int, orientation: int) -> None:
    with pool.connection() as connection:
        connection.execute(
            """UPDATE infer_run_items SET status = 'done', raw_text = %s, regions = %s, truncated = %s, elapsed_ms = %s,
                   orientation = %s, error_msg = NULL
               WHERE run_id = %s AND content_sha256 = %s AND status = 'claimed'""",
            (raw_text, Jsonb(regions), truncated, elapsed_ms, orientation, run_id, content_sha256),
        )


def mark_item_failed(pool: ConnectionPool, run_id: UUID, content_sha256: str, error: str) -> None:
    with pool.connection() as connection:
        connection.execute(
            """UPDATE infer_run_items SET retry_count = retry_count + 1, error_msg = %s,
                   status = CASE WHEN retry_count + 1 >= %s THEN 'failed' ELSE 'pending' END
               WHERE run_id = %s AND content_sha256 = %s AND status = 'claimed'""",
            (error[:2000], MAX_ITEM_RETRIES, run_id, content_sha256),
        )


def claim_resolved_run(pool: ConnectionPool) -> dict[str, Any] | None:
    """running -> merging for one run with no open items; the status change is the finalize lock."""
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"""UPDATE infer_runs SET status = 'merging', updated_at = clock_timestamp()
                WHERE run_id = (SELECT run_id FROM infer_runs run WHERE status = 'running'
                    AND NOT EXISTS (SELECT 1 FROM infer_run_items item WHERE item.run_id = run.run_id AND {OPEN})
                    ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED)
                RETURNING *""",
        ).fetchone()


def item_counts(pool: ConnectionPool, run_id: UUID) -> dict[str, int]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"SELECT {COUNTS} FROM infer_run_items item WHERE run_id = %s", (run_id,)
        ).fetchone()


class ReviewConflict(ValueError):
    pass


def review_item(pool: ConnectionPool, run_id: UUID, content_sha256: str, regions: list[dict[str, Any]] | None,
                revert: bool, review_status: str | None, reviewed_by: str) -> dict[str, Any] | None:
    """Save edits and/or a review decision. A saved image that stops being verified makes the run rebuild its set."""
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        current = cursor.execute(
            "SELECT status, review_status, saved_at FROM infer_run_items WHERE run_id = %s AND content_sha256 = %s FOR UPDATE",
            (run_id, content_sha256),
        ).fetchone()
        if current is None:
            return None
        if current["review_status"] == "removed":
            raise ReviewConflict("This image was removed from the run")
        status = review_status or ("edited" if regions is not None else "new" if revert else current["review_status"])
        if status == "verified" and current["status"] != "done":
            raise ReviewConflict("Only an image with a finished inference can be verified")
        cursor.execute(
            """UPDATE infer_run_items SET review_status = %s, reviewed_by = %s, reviewed_at = clock_timestamp(),
                   edited_regions = CASE WHEN %s THEN NULL WHEN %s::jsonb IS NOT NULL THEN %s::jsonb ELSE edited_regions END
               WHERE run_id = %s AND content_sha256 = %s""",
            (status, reviewed_by, revert, None if regions is None else Jsonb(regions), None if regions is None else Jsonb(regions),
             run_id, content_sha256),
        )
        if current["saved_at"] is not None and current["review_status"] == "verified" and status != "verified":
            cursor.execute("UPDATE infer_runs SET rebuild_requested_at = clock_timestamp() WHERE run_id = %s", (run_id,))
        if status == "removed":
            cursor.execute("UPDATE infer_run_items SET saved_at = NULL WHERE run_id = %s AND content_sha256 = %s",
                           (run_id, content_sha256))
    return get_item(pool, run_id, content_sha256)


def retry_item(pool: ConnectionPool, run_id: UUID, content_sha256: str) -> bool:
    """Queue a failed (or finished) image again; a finished run goes back to running."""
    with pool.connection() as connection:
        changed = connection.execute(
            """UPDATE infer_run_items SET status = 'pending', retry_count = 0, error_msg = NULL, claimed_at = NULL,
                   priority = (extract(epoch FROM clock_timestamp()) * 1000)::bigint
               WHERE run_id = %s AND content_sha256 = %s AND status IN ('done', 'failed') AND review_status <> 'removed'""",
            (run_id, content_sha256),
        ).rowcount == 1
        if changed:
            connection.execute(
                """UPDATE infer_runs SET status = 'running', updated_at = clock_timestamp()
                   WHERE run_id = %s AND status IN ('done', 'failed')""",
                (run_id,),
            )
    return changed


def claim_sync(pool: ConnectionPool) -> dict[str, Any] | None:
    """One run whose verified set is out of date, with the time its items are read at."""
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"""UPDATE infer_runs SET sync_claimed_at = clock_timestamp()
                WHERE run_id = (SELECT run_id FROM infer_runs run
                    WHERE (sync_claimed_at IS NULL OR sync_claimed_at < clock_timestamp() - %s * interval '1 second')
                      AND (rebuild_requested_at IS NOT NULL
                           OR EXISTS (SELECT 1 FROM infer_run_items item WHERE item.run_id = run.run_id AND {UNSAVED}))
                    ORDER BY updated_at LIMIT 1 FOR UPDATE SKIP LOCKED)
                RETURNING *, clock_timestamp() AS snapshot""",
            (SYNC_TIMEOUT_SECONDS,),
        ).fetchone()


def verified_items(pool: ConnectionPool, run_id: UUID, unsaved_only: bool) -> list[dict[str, Any]]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"""SELECT content_sha256, original_name, width, height, orientation,
                       coalesce(edited_regions, regions) AS regions
                FROM infer_run_items item WHERE run_id = %s AND {UNSAVED if unsaved_only else "review_status = 'verified'"}
                ORDER BY original_name, content_sha256""",
            (run_id,),
        ).fetchall()


def finish_sync(pool: ConnectionPool, run_id: UUID, snapshot: Any, verified_set_id: UUID | None, rebuilt: bool) -> None:
    """Items reviewed before the snapshot are now in the set; a rebuild request made after it stays pending."""
    with pool.connection() as connection:
        connection.execute(
            """UPDATE infer_run_items SET saved_at = reviewed_at
               WHERE run_id = %s AND review_status = 'verified' AND reviewed_at <= %s""",
            (run_id, snapshot),
        )
        if rebuilt:
            connection.execute(
                "UPDATE infer_run_items SET saved_at = NULL WHERE run_id = %s AND review_status <> 'verified'", (run_id,)
            )
        connection.execute(
            """UPDATE infer_runs SET verified_set_id = %s, sync_claimed_at = NULL, sync_error = NULL,
                   rebuild_requested_at = CASE WHEN %s AND rebuild_requested_at <= %s THEN NULL ELSE rebuild_requested_at END
               WHERE run_id = %s""",
            (verified_set_id, rebuilt, snapshot, run_id),
        )


def fail_sync(pool: ConnectionPool, run_id: UUID, error: str) -> None:
    with pool.connection() as connection:
        connection.execute(
            """UPDATE infer_runs SET sync_error = %s,
                   sync_claimed_at = clock_timestamp() - (%s - %s) * interval '1 second'
               WHERE run_id = %s""",
            (error[:2000], SYNC_TIMEOUT_SECONDS, SYNC_RETRY_SECONDS, run_id),
        )


def finish_run(pool: ConnectionPool, run_id: UUID, status: str, annotation_set_id: UUID | None, error: str | None) -> None:
    with pool.connection() as connection:
        connection.execute(
            """UPDATE infer_runs SET status = %s, annotation_set_id = %s, error_msg = %s, updated_at = clock_timestamp()
               WHERE run_id = %s""",
            (status, annotation_set_id, error, run_id),
        )


def cancel_run(pool: ConnectionPool, run_id: UUID) -> bool:
    with pool.connection() as connection:
        return connection.execute(
            """UPDATE infer_runs SET status = 'cancelled', updated_at = clock_timestamp()
               WHERE run_id = %s AND status = 'running'""",
            (run_id,),
        ).rowcount == 1


def get_run_row(pool: ConnectionPool, run_id: UUID) -> dict[str, Any] | None:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("SELECT * FROM infer_runs WHERE run_id = %s", (run_id,)).fetchone()
