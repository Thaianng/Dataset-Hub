"""Resume staged archive extraction/import under a database advisory lock."""

import logging
from threading import Event, Thread
from psycopg.rows import dict_row
from storage_api.deps import StorageContext
from storage_api.archive_review_models import ArchiveReview
from storage_api.archive_review_extract import extract_review
from storage_api.archive_review_import import import_review

logger = logging.getLogger(__name__)


def process_review(storage: StorageContext) -> bool:
    with storage.database.comparison_connection() as connection:
        if not connection.execute("SELECT pg_try_advisory_lock(hashtext('archive-review-worker'))").fetchone()[0]:
            return False
        try:
            with connection.cursor(row_factory=dict_row) as cursor:
                row = cursor.execute("SELECT * FROM ingest_archive_reviews WHERE status IN ('queued','extracting','importing') ORDER BY created_at LIMIT 1").fetchone()
            if row is None:
                return False
            review = ArchiveReview.model_validate(row)
            connection.execute("UPDATE ingest_archive_reviews SET status=%s,error=NULL WHERE review_id=%s", ('extracting' if review.phase=='extract' else 'importing',review.review_id))
            connection.commit()
            try:
                if review.phase == 'extract':
                    extract_review(storage.s3,storage.database,review)
                else:
                    import_review(storage,review)
            except Exception as error:
                logger.exception('Archive review failed',extra={'review_id':str(review.review_id),'phase':review.phase})
                connection.execute("UPDATE ingest_archive_reviews SET status='failed',error=%s WHERE review_id=%s", (f'{type(error).__name__}: {error}',review.review_id))
            else:
                connection.execute('UPDATE ingest_archive_reviews SET status=%s,error=NULL WHERE review_id=%s', ('review' if review.phase=='extract' else 'done',review.review_id))
            connection.commit()
            return True
        finally:
            connection.execute("SELECT pg_advisory_unlock(hashtext('archive-review-worker'))")


def start_review_worker(storage: StorageContext, stopped: Event) -> Thread:
    def run() -> None:
        storage.database.wait_for_schema()
        while not stopped.is_set():
            try:
                worked = process_review(storage)
            except Exception:
                logger.exception('Archive review worker failed to poll database')
                worked = False
            if not worked:
                stopped.wait(5)
    worker = Thread(target=run,name='archive-review-worker',daemon=True)
    worker.start()
    return worker
