"""Durable derived indexes; compare fingerprints with indexed SQL joins."""

from uuid import UUID
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from storage_api.database import DatabaseConnector
from storage_api.comparison_models import ComparisonIndex, ComparisonSummary


JOIN = """FROM (SELECT * FROM comparison_members WHERE index_key=%s) b
    FULL JOIN (SELECT * FROM comparison_members WHERE index_key=%s) a USING(asset_id)"""
CHANGED = """b.asset_id IS NULL OR a.asset_id IS NULL OR b.image_hash<>a.image_hash
    OR b.label_hash<>a.label_hash OR b.metadata_hash<>a.metadata_hash
    OR (a.split<>b.split AND NOT (%s AND a.split=''))"""


def get_index(database: DatabaseConnector, key: str) -> ComparisonIndex:
    with database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT * FROM comparison_indexes WHERE index_key=%s", (key,)).fetchone()
    if row is None:
        raise ValueError(f"Comparison index not found: {key}")
    return ComparisonIndex.model_validate(row)


def queue_index(database: DatabaseConnector, key: str, dataset_id: UUID, version: str | None, kind: str, revision: int | None, total: int) -> ComparisonIndex:
    # Warm reads issue no INSERT. Concurrent bootstrap requests share the same PK.
    with database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        existing = cursor.execute("SELECT * FROM comparison_indexes WHERE index_key=%s", (key,)).fetchone()
        if existing is not None:
            return ComparisonIndex.model_validate(existing)
        inserted = cursor.execute(
            "INSERT INTO comparison_indexes(index_key,dataset_id,version_name,kind,revision,total,state) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *",
            (key,dataset_id,version,kind,revision,total,"ready" if kind=="empty" else "queued"),
        ).fetchone()
        if inserted is not None:
            return ComparisonIndex.model_validate(inserted)
    return get_index(database,key)


def summary(database: DatabaseConnector, before: ComparisonIndex, after: ComparisonIndex) -> ComparisonSummary:
    with database.comparison_connection() as connection:
        cached = connection.execute("SELECT summary FROM comparison_summaries WHERE before_key=%s AND after_key=%s",
            (before.index_key,after.index_key)).fetchone()
        if cached:
            return ComparisonSummary.model_validate(cached[0])
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(f"""SELECT count(b.asset_id) AS images_before,count(a.asset_id) AS images_after,
                count(*) FILTER(WHERE b.asset_id IS NULL) AS added_count,
                count(*) FILTER(WHERE a.asset_id IS NULL) AS removed_count,
                count(*) FILTER(WHERE b.image_hash<>a.image_hash) AS replaced_count,
                count(*) FILTER(WHERE {CHANGED}) AS changed_count,
                count(*) FILTER(WHERE coalesce(b.label_hash,decode('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855','hex')) <> coalesce(a.label_hash,decode('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855','hex'))) AS labels_changed_count,
                count(*) FILTER(WHERE b.metadata_hash<>a.metadata_hash OR
                    (a.split<>b.split AND NOT (%s AND a.split=''))) AS metadata_changed_count,
                coalesce(sum(b.label_count),0) AS labels_before,coalesce(sum(a.label_count),0) AS labels_after
                {JOIN}""", (after.kind=="working",after.kind=="working",before.index_key,after.index_key)).fetchone()
        result = ComparisonSummary.model_validate(row)
        connection.execute("INSERT INTO comparison_summaries VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            (before.index_key,after.index_key,Jsonb(result.model_dump())))
    return result
