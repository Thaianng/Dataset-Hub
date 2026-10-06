"""Build durable indexes outside HTTP requests, with one worker across processes."""

import logging
from threading import Event, Thread

from psycopg.rows import dict_row
from storage_api.comparison_artifacts import ensure_artifact
from storage_api.comparison_builder import build_index
from storage_api.comparison_models import ComparisonIndex
from storage_api.label_search import build_search_batch, link_search_batch
from storage_api.deps import StorageContext

logger=logging.getLogger(__name__)
WORKER_LOCK=4387912301


def run_worker(storage: StorageContext,stopped: Event) -> None:
    backfilled=False
    while not stopped.wait(1):
        try:
            with storage.database.comparison_connection() as connection:
                if not connection.execute("SELECT pg_try_advisory_lock(%s)",(WORKER_LOCK,)).fetchone()[0]:
                    continue
                try:
                    if not backfilled:
                        connection.execute("INSERT INTO comparison_indexes(index_key,dataset_id,version_name,kind,total) "
                            "SELECT 'v3:'||v.dataset_id||':'||v.members_snapshot_id||':'||encode(v.manifest_sha256,'hex'), "
                            "v.dataset_id,v.dataset_version,'version',v.member_count FROM dataset_versions v JOIN datasets d ON d.dataset_id=v.dataset_id "
                            "WHERE d.deleted_at IS NULL AND v.members_snapshot_id IS NOT NULL ON CONFLICT DO NOTHING")
                        connection.commit()
                        backfilled=True
                    with connection.cursor(row_factory=dict_row) as cursor:
                        row=cursor.execute("SELECT i.* FROM comparison_indexes i JOIN datasets d USING(dataset_id) "
                            "WHERE i.index_key LIKE 'v3:%' AND i.state IN ('queued','building') AND d.deleted_at IS NULL ORDER BY i.created_at LIMIT 1").fetchone()
                    if row:
                        index=ComparisonIndex.model_validate(row)
                        connection.execute("UPDATE comparison_indexes SET state='building',error=NULL WHERE index_key=%s",(index.index_key,))
                        connection.commit()
                        try:
                            build_index(storage,index,stopped)
                        except Exception as error:
                            # Errors remain visible to clients; never publish a partial index.
                            connection.execute("UPDATE comparison_indexes SET state=%s,error=%s WHERE index_key=%s",
                                ("queued" if isinstance(error,InterruptedError) else "failed",str(error),index.index_key))
                            connection.commit()
                            logger.exception("Comparison index failed",extra={"index_key":index.index_key})
                    else:
                        coverage = connection.execute("SELECT index_key FROM comparison_indexes "
                            "WHERE kind='working' AND state='ready' AND task_coverage IS NULL LIMIT 1").fetchone()
                        if coverage:
                            from storage_api.dataset_coverage import cache_task_coverage
                            try:
                                cache_task_coverage(connection, coverage[0])
                            except Exception as error:
                                connection.rollback()
                                connection.execute("UPDATE comparison_indexes SET state='failed',error=%s WHERE index_key=%s",
                                    (str(error), coverage[0]))
                                logger.exception("Task coverage failed", extra={"index_key": coverage[0]})
                            connection.commit()
                        artifact=connection.execute("SELECT a.artifact_key,a.annotation_set_id FROM comparison_artifacts a "
                            "JOIN annotation_sets s ON s.annotation_set_id=a.annotation_set_id JOIN datasets d ON d.dataset_id=s.dataset_id "
                            "WHERE a.artifact_key LIKE 'v3:%' AND a.state IN ('queued','building') AND d.deleted_at IS NULL LIMIT 1").fetchone()
                        connection.commit()
                        if artifact:
                            descriptor=storage.database.annotation_set_metadata(artifact[1])
                            if descriptor is None:
                                raise ValueError(f"Queued annotation disappeared: {artifact[1]}")
                            try:
                                ensure_artifact(storage,descriptor,stopped)
                            except Exception:
                                logger.exception("Comparison artifact failed",extra={"artifact_key":artifact[0]})
                        else:
                            link_search_batch(storage.database)
                            build_search_batch(storage.database,stopped)
                    connection.execute("DELETE FROM comparison_indexes WHERE kind='working' AND created_at<clock_timestamp()-interval '1 day' AND state<>'building'")
                    connection.commit()
                finally:
                    # Session locks survive a transaction rollback and must be released explicitly.
                    connection.rollback()
                    connection.execute("SELECT pg_advisory_unlock(%s)",(WORKER_LOCK,))
                    connection.commit()
        except Exception:
            logger.exception("Comparison queue unavailable; retrying on next poll")


def start_comparison_worker(storage: StorageContext,stopped: Event) -> Thread:
    worker=Thread(target=run_worker,args=(storage,stopped),name="comparison-index",daemon=True)
    worker.start()
    return worker
