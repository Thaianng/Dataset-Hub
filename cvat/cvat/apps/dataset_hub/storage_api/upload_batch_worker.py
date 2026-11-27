"""Process resumable CLI ingest batches outside HTTP request lifetimes."""

import logging
from threading import Event, Thread

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from storage_api.deps import StorageContext
from storage_api.ingest import run_batch
from storage_api.models import IngestCommitRequest

logger = logging.getLogger(__name__)
WORKER_LOCK = "dataset-hub:upload-batch-worker"


def claim_batch(storage: StorageContext) -> dict[str, object] | None:
    with storage.database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """SELECT session_id,batch_id,request_body
                   FROM upload_session_batches WHERE status='queued'
                   ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1"""
            ).fetchone()
            if row is None:
                return None
            cursor.execute(
                """UPDATE upload_session_batches SET status='running',error=NULL,updated_at=now()
                   WHERE session_id=%s AND batch_id=%s""",
                (row["session_id"], row["batch_id"]),
            )
            return dict(row)


def finish_batch(
    storage: StorageContext,
    row: dict[str, object],
    report: dict[str, object] | None,
    error: str | None,
) -> None:
    next_status = "completed" if error is None else "failed"
    with storage.database.comparison_connection() as connection:
        connection.execute(
            """UPDATE upload_session_batches SET status=%s,report=%s,error=%s,updated_at=now()
               WHERE session_id=%s AND batch_id=%s""",
            (
                next_status,
                None if report is None else Jsonb(report),
                error,
                row["session_id"],
                row["batch_id"],
            ),
        )
        if error is not None:
            connection.execute(
                """UPDATE upload_sessions SET status='failed',error=%s,updated_at=now()
                   WHERE session_id=%s""",
                (error, row["session_id"]),
            )


def run_worker(storage: StorageContext, stopped: Event) -> None:
    storage.database.wait_for_schema()
    with storage.database.comparison_connection() as lock_connection:
        acquired = lock_connection.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s))", (WORKER_LOCK,)
        ).fetchone()
        # The session lock outlives the transaction; an open transaction here would pin the vacuum horizon
        # of the whole database for as long as the process lives.
        lock_connection.commit()
        if acquired is None or not bool(acquired[0]):
            logger.info("upload batch worker lock is held by another process")
            return
        try:
            with storage.database.comparison_connection() as connection:
                connection.execute(
                    "UPDATE upload_session_batches SET status='queued',updated_at=now() WHERE status='running'"
                )
            while not stopped.is_set():
                row = claim_batch(storage)
                if row is None:
                    stopped.wait(0.5)
                    continue
                try:
                    body = IngestCommitRequest.model_validate(row["request_body"])
                    result = run_batch(
                        storage.s3,
                        storage.database,
                        body,
                        storage.settings.ingest_workers,
                        storage.settings.max_image_bytes,
                        storage.settings.max_audio_bytes,
                    )
                    finish_batch(storage, row, result.model_dump(mode="json"), None)
                except Exception as error:
                    message = f"{type(error).__name__}: {error}"[:4096]
                    finish_batch(storage, row, None, message)
                    logger.exception(
                        "upload batch processing failed",
                        extra={"session_id": str(row["session_id"]), "batch_id": row["batch_id"]},
                    )
        finally:
            lock_connection.execute("SELECT pg_advisory_unlock(hashtext(%s))", (WORKER_LOCK,))
            lock_connection.commit()


def start_upload_batch_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(
        target=run_worker,
        args=(storage, stopped),
        name="upload-batch-worker",
        daemon=True,
    )
    worker.start()
    return worker
