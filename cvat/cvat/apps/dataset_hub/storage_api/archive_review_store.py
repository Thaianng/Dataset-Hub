"""Persist staged files and resumable archive review operations."""

from uuid import UUID, uuid4
from psycopg.rows import dict_row
from storage_api.database import DatabaseConnector
from storage_api.archive_review_models import ArchiveReview, ArchiveEntry


def queue_review(database: DatabaseConnector, source_id: UUID, item_index: int, key: str, filename: str) -> UUID:
    with database.comparison_connection() as connection:
        source = connection.execute('SELECT dataset_id,created_by FROM ingest_sources WHERE source_id=%s', (source_id,)).fetchone()
        if source is None:
            raise ValueError(f'Unknown source: source_id={source_id}')
        row = connection.execute('''INSERT INTO ingest_archive_reviews(review_id,source_id,item_index,dataset_id,
            archive_key,filename,status,phase,created_by) VALUES(%s,%s,%s,%s,%s,%s,'queued','extract',%s)
            ON CONFLICT(source_id,item_index) DO UPDATE SET source_id=excluded.source_id
            RETURNING review_id''', (uuid4(),source_id,item_index,source[0],key,filename,str(source[1]))).fetchone()
        return row[0]


def review_entries(database: DatabaseConnector, review_id: UUID, role: str) -> list[ArchiveEntry]:
    with database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute('SELECT * FROM ingest_archive_entries WHERE review_id=%s AND role=%s ORDER BY path', (review_id,role)).fetchall()
            return [ArchiveEntry.model_validate(row) for row in rows]


def read_review(database: DatabaseConnector, review_id: UUID) -> ArchiveReview:
    with database.comparison_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute('SELECT * FROM ingest_archive_reviews WHERE review_id=%s', (review_id,)).fetchone()
            if row is None:
                raise ValueError(f'Unknown archive review: review_id={review_id}')
            return ArchiveReview.model_validate(row)
