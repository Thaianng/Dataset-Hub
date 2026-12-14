"""Scheduling of durable Working tickets; the worker holds its session lock through publication."""

# An immutable ticket is addressed by its dataset, generation and numeric revision.
# A late insert of an older ticket must not supersede a newer request, even after restart.
# Unknown size falls back to the last completed size, then the maximum cooldown.
NEXT_INDEX = """
WITH current_working AS (
    SELECT i.*, r.n_assets
    FROM comparison_indexes i
    JOIN datasets d USING(dataset_id)
    LEFT JOIN dataset_readiness r USING(dataset_id)
    WHERE i.kind='working' AND d.deleted_at IS NULL AND d.working_revert_version IS NULL
      AND i.index_key = 'v3:' || i.dataset_id || ':working:' || d.working_generation || ':' || i.revision
), latest AS (
    SELECT DISTINCT ON (dataset_id) * FROM current_working
    ORDER BY dataset_id, revision DESC
), last_ready AS (
    SELECT DISTINCT ON (dataset_id) dataset_id, coalesce(completed_at,created_at) AS finished, total
    FROM current_working WHERE state='ready'
    ORDER BY dataset_id, revision DESC
), candidates AS (
    SELECT i.index_key, coalesce(nullif(greatest(i.n_assets,i.total),0),nullif(done.total,0),30000) AS size,
           done.finished
    FROM latest i LEFT JOIN last_ready done USING(dataset_id)
    WHERE i.state IN ('queued','building')
    UNION ALL
    SELECT i.index_key, i.total, NULL
    FROM comparison_indexes i JOIN datasets d USING(dataset_id)
    WHERE i.kind='version' AND i.index_key LIKE 'v3:%'
      AND i.state IN ('queued','building') AND d.deleted_at IS NULL
)
SELECT i.* FROM candidates c JOIN comparison_indexes i USING(index_key)
WHERE c.finished IS NULL OR c.finished <= statement_timestamp()
    - least(interval '1 hour',c.size * interval '120 milliseconds')
ORDER BY i.state='building' DESC, i.created_at < statement_timestamp()-interval '6 hours' DESC,
         c.size, i.created_at, i.index_key LIMIT 1
"""

# Executed only under the comparison worker lock. A superseded 'building' row here
# belongs to an interrupted worker. Keep the last successful result until replaced.
EXPIRE_WORKING_INDEXES = """
DELETE FROM comparison_indexes old USING datasets d
WHERE old.dataset_id=d.dataset_id AND old.kind='working'
  AND coalesce(old.completed_at,old.created_at) < statement_timestamp()-interval '1 day'
  AND (old.state='failed' OR old.index_key IS DISTINCT FROM
       'v3:' || old.dataset_id || ':working:' || d.working_generation || ':' || old.revision
    OR EXISTS (
        SELECT 1 FROM comparison_indexes newer
        WHERE newer.dataset_id=old.dataset_id AND newer.kind='working'
          AND newer.index_key='v3:' || old.dataset_id || ':working:' || d.working_generation || ':' || newer.revision
          AND newer.revision>old.revision AND (old.state<>'ready'
               OR (newer.state='ready' AND newer.task_coverage IS NOT NULL))
    ))
"""

LAST_COVERAGE = """
SELECT i.task_coverage FROM comparison_indexes i JOIN datasets d USING(dataset_id)
WHERE i.dataset_id=%s AND i.kind='working' AND i.state='ready'
  AND i.task_coverage IS NOT NULL AND d.working_revert_version IS NULL
  AND i.index_key='v3:' || i.dataset_id || ':working:' || d.working_generation || ':' || i.revision
ORDER BY i.revision DESC LIMIT 1
"""

# Re-check the generation just before publication, after computing coverage. No row lock: every
# label save updates this datasets row, so FOR SHARE would make saves wait for the publication
# commit. A restore that commits after this read publishes a key of the old generation, which
# NEXT_INDEX, LAST_COVERAGE and the comparison routes never read.
PUBLICATION_GUARD = """
SELECT working_generation,working_revert_version FROM datasets WHERE dataset_id=%s
"""
