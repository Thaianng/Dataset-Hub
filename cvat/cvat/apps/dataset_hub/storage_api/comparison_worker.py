"""Build durable indexes outside HTTP requests, with one worker across processes."""

import logging
import time
from threading import Event, Thread

from psycopg.rows import dict_row
from storage_api.comparison_artifacts import ensure_artifact
from storage_api.comparison_builder import build_index
from storage_api.comparison_models import ComparisonIndex
from storage_api.label_search import build_search_batch, link_search_batch
from storage_api.deps import StorageContext

logger=logging.getLogger(__name__)
WORKER_LOCK=4387912301
# Resume an interrupted build, then smallest first so one huge dataset does not hold every other
# index back for a day; anything waiting over 6 hours goes first so large ones still get built.
# Only the newest working index of a dataset is built: every page view of a dataset that is being
# labelled queues its current revision, and building each stale one in turn kept a CPU busy forever.
NEXT_INDEX=("SELECT i.* FROM comparison_indexes i JOIN datasets d USING(dataset_id) "
    "WHERE i.index_key LIKE 'v3:%' AND i.state IN ('queued','building') AND d.deleted_at IS NULL "
    "AND NOT (i.kind='working' AND EXISTS (SELECT 1 FROM comparison_indexes newer WHERE newer.dataset_id=i.dataset_id "
    "AND newer.kind='working' AND newer.created_at>i.created_at)) "
    # A dataset rebuilt recently waits before the next rebuild: 120 ms per image, at most an hour
    # (label-30k: one hour, 1k images: two minutes). The catalog shows the last counts meanwhile.
    "AND NOT (i.kind='working' AND i.state='queued' AND EXISTS (SELECT 1 FROM comparison_indexes done "
    "WHERE done.dataset_id=i.dataset_id AND done.kind='working' AND done.state='ready' "
    "AND done.created_at>clock_timestamp()-least(interval '1 hour', i.total*interval '120 milliseconds'))) "
    "ORDER BY i.state='building' DESC, i.created_at<clock_timestamp()-interval '6 hours' DESC, i.total, i.created_at LIMIT 1")
# Drop day-old working indexes only once a newer one replaced them, or to retry a failure. Deleting
# the current one made the next page view queue the same build again, so large datasets were
# rebuilt from scratch every day and kept Postgres busy.
EXPIRE_WORKING_INDEXES=("DELETE FROM comparison_indexes old WHERE old.kind='working' "
    "AND old.created_at<clock_timestamp()-interval '1 day' AND old.state<>'building' "
    "AND (old.state='failed' OR EXISTS (SELECT 1 FROM comparison_indexes newer "
    "WHERE newer.dataset_id=old.dataset_id AND newer.kind='working' AND newer.created_at>old.created_at))")

# Label rows of annotation files no annotation set uses any more: an artifact is keyed by file content
# and outlived the datasets deleted under it, and v1/v2 keys are no longer read. They were 4.7 of the
# 7 million rows (13 GB) on prod 2026-12-11. A file uploaded again later is simply indexed again.
PURGE_UNUSED_ARTIFACTS=("DELETE FROM comparison_artifacts WHERE artifact_key IN (SELECT a.artifact_key FROM comparison_artifacts a "
    "WHERE a.state<>'building' AND (a.artifact_key NOT LIKE 'v3:%%' OR NOT EXISTS (SELECT 1 FROM annotation_sets s "
    "WHERE s.content_sha256=decode(split_part(a.artifact_key,':',2),'hex') AND s.task=split_part(a.artifact_key,':',3) "
    "AND s.annotation_format=split_part(a.artifact_key,':',4))) LIMIT %s)")
PURGE_EVERY_SECONDS=600
PURGE_BATCH=20


def run_worker(storage: StorageContext,stopped: Event) -> None:
    backfilled=False
    purged_at=0.0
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
                        row=cursor.execute(NEXT_INDEX).fetchone()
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
                            if time.monotonic()-purged_at>PURGE_EVERY_SECONDS:
                                purged_at=time.monotonic()
                                connection.execute(PURGE_UNUSED_ARTIFACTS,(PURGE_BATCH,))
                                connection.commit()
                    connection.execute(EXPIRE_WORKING_INDEXES)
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
