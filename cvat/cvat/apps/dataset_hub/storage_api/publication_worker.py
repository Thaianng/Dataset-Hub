"""Advance queued uploads independently of browsers, with a PostgreSQL lock across Hub processes."""

import logging
from threading import Event, Thread

import psycopg
from psycopg.rows import dict_row

from storage_api.coder_client import CoderConnectionError, configured_coder
from storage_api.deps import StorageContext
from storage_api.ivp import IvpError, configured_ivp
from storage_api.model_publications import Publication, advance_publication

logger = logging.getLogger(__name__)
WORKER_LOCK = 4387912307


def run_worker(storage: StorageContext, stopped: Event) -> None:
    while not stopped.wait(10):
        try:
            with storage.database.comparison_connection() as conn:
                if not conn.execute("SELECT pg_try_advisory_lock(%s)", (WORKER_LOCK,)).fetchone()[0]:
                    continue
                try:
                    with conn.cursor(row_factory=dict_row) as cursor:
                        rows = cursor.execute("SELECT * FROM model_publications WHERE state IN "
                            "('waiting_training','exporting','uploading') ORDER BY updated_at LIMIT 10").fetchall()
                    conn.commit()
                    for row in rows:
                        if stopped.is_set():
                            break
                        publication = Publication.model_validate(row)
                        try:
                            coder = configured_coder()
                            advance_publication(conn, publication, coder, coder.workspace(), configured_ivp())
                        except (CoderConnectionError, IvpError, ValueError, OSError) as error:
                            conn.rollback()
                            conn.execute("UPDATE model_publications SET state='failed',error=%s,updated_at=now() WHERE id=%s",
                                (str(error), publication.id))
                            conn.commit()
                            logger.exception("Model publication failed", extra={"publication_id": str(publication.id)})
                finally:
                    conn.rollback()
                    conn.execute("SELECT pg_advisory_unlock(%s)", (WORKER_LOCK,))
                    conn.commit()
        except psycopg.Error:
            logger.exception("Publication queue unavailable; retrying on next poll")


def start_publication_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=run_worker, args=(storage, stopped), name="model-publication", daemon=True)
    worker.start()
    return worker
