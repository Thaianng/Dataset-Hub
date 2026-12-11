"""Count images with nonempty labels per task in the current working snapshot."""

from typing import Annotated
from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, TypeAdapter

from storage_api.db.annotations import ACTIVE_ANNOTATION_SET_CONDITION
from storage_api.db.comparisons import queue_index
from storage_api.deps import StorageContext
from storage_api.models import DatasetCatalogItem, DatasetCover, DatasetResponse, DatasetTaskCoverage, TaskCoverageState


class CoverageCount(BaseModel):
    task: str
    n_labeled_assets: Annotated[int, Field(ge=0)]


class CoverageTask(BaseModel):
    task: str
    label: str
    has_annotations: bool


def cache_task_coverage(connection: Connection, index_key: str) -> None:
    """Count each image once per task; empty CVAT checkpoints do not count."""
    connection.execute("""
        UPDATE comparison_indexes SET task_coverage = (
            SELECT coalesce(jsonb_agg(to_jsonb(counts) ORDER BY task), '[]'::jsonb)
            FROM (
                SELECT entry->'revision'->>'task' AS task,
                    count(DISTINCT member.image_hash) AS n_labeled_assets
                FROM comparison_members member
                CROSS JOIN LATERAL jsonb_array_elements(member.labels) entry
                JOIN comparison_label_rows labels ON labels.artifact_key = entry->>'artifact'
                    AND labels.reference = entry->>'reference'
                WHERE member.index_key = %s AND labels.label_count > 0
                GROUP BY entry->'revision'->>'task'
            ) counts
        ) WHERE index_key = %s
    """, (index_key, index_key))


def last_task_coverage(storage: StorageContext, dataset_id: UUID, n_assets: int) -> dict[str, int]:
    """Counts of the latest finished working index, shown while a newer revision is still being counted.

    A dataset under active labelling gets a new revision on every save, and rebuilding its index takes
    minutes, so without this the catalog would show "counting" instead of a number most of the day.
    """
    with storage.database.comparison_connection() as connection:
        row = connection.execute("SELECT task_coverage FROM comparison_indexes WHERE dataset_id=%s AND kind='working' "
            "AND state='ready' AND task_coverage IS NOT NULL ORDER BY created_at DESC LIMIT 1", (dataset_id,)).fetchone()
    if row is None:
        return {}
    counts = {item.task: item.n_labeled_assets for item in TypeAdapter(list[CoverageCount]).validate_python(row[0])}
    # Images removed since then would make the old counts exceed the dataset; show "counting" instead.
    return {} if any(count > n_assets for count in counts.values()) else counts


def catalog_item(storage: StorageContext, dataset: DatasetResponse, cover: DatasetCover | None) -> DatasetCatalogItem:
    """Reuse the revision-pinned index; never report an unfinished count as zero."""
    from storage_api.comparison_builder import working_key
    with storage.database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(f"""
            WITH active AS (
                SELECT DISTINCT s.task, s.review_status FROM annotation_sets s
                WHERE s.dataset_id = %s
                    AND {ACTIVE_ANNOTATION_SET_CONDITION.format(alias='s')}
            ), tasks AS (
                SELECT unnest(%s::text[]) AS task UNION SELECT task FROM active
            )
            SELECT tasks.task, coalesce(definitions.label, tasks.task) AS label,
                EXISTS(SELECT 1 FROM active WHERE active.task = tasks.task
                    AND active.review_status IN ('accepted', 'pending')) AS has_annotations
            FROM tasks LEFT JOIN task_definitions definitions USING(task)
            ORDER BY definitions.sort_order NULLS LAST, tasks.task
        """, (dataset.dataset_id, dataset.task_categories)).fetchall()
    tasks = TypeAdapter(list[CoverageTask]).validate_python(rows)
    state: TaskCoverageState = "ready"
    error: str | None = None
    counts: dict[str, int] = {}
    if dataset.n_assets and any(task.has_annotations for task in tasks):
        if storage.database.working_state(dataset.dataset_id).reverting_to is not None:
            state = "updating"
        else:
            key, revision = working_key(storage, dataset.dataset_id)
            index = queue_index(storage.database, key, dataset.dataset_id, None, "working", revision, dataset.n_assets)
            with storage.database.comparison_connection() as connection:
                cached = connection.execute("SELECT task_coverage FROM comparison_indexes WHERE index_key = %s", (key,)).fetchone()
            if cached is None:
                raise ValueError(f"Coverage index disappeared: dataset={dataset.dataset_id}, index={key}")
            if index.state == "failed":
                if index.error is None:
                    raise ValueError(f"Failed coverage index has no error: dataset={dataset.dataset_id}, index={key}")
                state, error = "failed", index.error
            elif index.state != "ready" or cached[0] is None:
                state = "pending"
                counts = last_task_coverage(storage, dataset.dataset_id, dataset.n_assets)
            else:
                counts = {item.task: item.n_labeled_assets for item in TypeAdapter(list[CoverageCount]).validate_python(cached[0])}
                if any(count > dataset.n_assets for count in counts.values()):
                    raise ValueError(f"Coverage exceeds dataset images: dataset={dataset.dataset_id}, images={dataset.n_assets}, counts={counts}")
    return DatasetCatalogItem(**dataset.model_dump(), cover=cover, task_coverage_state=state, task_coverage_error=error,
        task_coverage=[DatasetTaskCoverage(task=task.task, label=task.label,
            n_labeled_assets=counts.get(task.task, 0) if state == "ready" or not task.has_annotations
                else counts.get(task.task)) for task in tasks])
