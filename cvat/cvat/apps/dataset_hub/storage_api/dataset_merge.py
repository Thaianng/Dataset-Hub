"""Atomically clone two working datasets, preserving pinned annotation references."""

from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from storage_api.db.annotations import ACTIVE_ANNOTATION_SET_CONDITION, EFFECTIVE_ANNOTATION_SET_CONDITION
from storage_api.errors import ConflictError
from storage_api.models import Slug


class MergeSources(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_ids: list[UUID] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def distinct_sources(self) -> "MergeSources":
        if len(set(self.source_ids)) != 2:
            raise ValueError("Choose two different source datasets")
        return self


class MergeRequest(MergeSources):
    dataset_id: UUID
    slug: Slug
    pretty_name: str = Field(min_length=1, max_length=256)
    preferred_source_id: UUID
    expected_revisions: dict[UUID, int]

    @model_validator(mode="after")
    def validate_destination(self) -> "MergeRequest":
        if self.dataset_id in self.source_ids or self.preferred_source_id not in self.source_ids:
            raise ValueError("Use a new destination ID and select one of the two sources as preferred")
        if set(self.expected_revisions) != set(self.source_ids):
            raise ValueError("Preview both source datasets before merging")
        return self


class MergeSource(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    dataset_id: UUID
    pretty_name: str
    working_content_revision: int
    n_assets: int
    cvat_tasks: int


class MergePreview(BaseModel):
    sources: list[MergeSource]
    n_assets: int
    duplicate_images: int
    overlapping_label_tasks: int


def prepare_merge(connection: Connection, source_ids: list[UUID]) -> MergePreview:
    """Materialize current membership once while both dataset rows are locked."""
    with connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""SELECT dataset_id,pretty_name,working_content_revision,
            (SELECT count(DISTINCT content_sha256) FROM image_aliases a WHERE a.dataset_id=d.dataset_id
                AND a.discarded_at IS NULL AND a.superseded_by IS NULL) AS n_assets,
            (SELECT count(*) FROM cvat_tasks t WHERE t.dataset_id=d.dataset_id AND NOT t.archived) AS cvat_tasks
            FROM datasets d WHERE dataset_id=ANY(%s) AND deleted_at IS NULL
            AND working_revert_version IS NULL ORDER BY dataset_id FOR UPDATE OF d""", (source_ids,)).fetchall()
    if len(rows) != 2:
        raise ConflictError("A source was deleted or has an unfinished workspace operation; refresh both datasets")
    connection.execute("""CREATE TEMP TABLE merge_images ON COMMIT DROP AS
        SELECT DISTINCT dataset_id,content_sha256 FROM image_aliases
        WHERE dataset_id=ANY(%s) AND discarded_at IS NULL AND superseded_by IS NULL""", (source_ids,))
    connection.execute("CREATE INDEX ON merge_images(dataset_id,content_sha256)")
    connection.execute(f"""CREATE TEMP TABLE merge_labels ON COMMIT DROP AS
        SELECT DISTINCT s.dataset_id,s.annotation_set_id,s.task,sa.content_sha256
        FROM annotation_sets s JOIN annotation_set_assets sa USING(annotation_set_id)
        JOIN merge_images i ON i.dataset_id=s.dataset_id AND i.content_sha256=sa.content_sha256
        WHERE s.review_status IN ('accepted','pending')
        AND {ACTIVE_ANNOTATION_SET_CONDITION.format(alias='s')}
        AND {EFFECTIVE_ANNOTATION_SET_CONDITION.format(alias='s', asset='sa.content_sha256')}""")
    connection.execute("CREATE INDEX ON merge_labels(content_sha256,task,dataset_id)")
    total, unique = connection.execute("SELECT count(*),count(DISTINCT content_sha256) FROM merge_images").fetchone()
    overlaps = connection.execute("""SELECT count(*) FROM (SELECT content_sha256,task FROM merge_labels
        GROUP BY content_sha256,task HAVING count(DISTINCT dataset_id)>1) pairs""").fetchone()[0]
    return MergePreview(sources=[MergeSource.model_validate(row) for row in rows], n_assets=unique,
        duplicate_images=total-unique, overlapping_label_tasks=overlaps)


def write_merge(connection: Connection, body: MergeRequest, actor_id: UUID, actor: str) -> None:
    """Keep all chosen labels and historical names without copying storage objects."""
    metadata = {"merge_request": body.model_dump(mode="json")}
    connection.execute("""INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id,status,visibility,gated,
        is_synthetic,license,task_categories,languages,tags,annotations_creators,description,metadata)
        SELECT %s,%s,%s,%s,'draft',
            CASE WHEN bool_or(visibility='confidential') THEN 'confidential'
                 WHEN bool_or(visibility='restricted') THEN 'restricted' ELSE 'private' END,
            CASE WHEN bool_or(gated='manual') THEN 'manual' WHEN bool_or(gated='auto') THEN 'auto' ELSE 'none' END,
            bool_or(is_synthetic),CASE WHEN count(DISTINCT license)=1 AND count(license)=2 THEN min(license) ELSE NULL END,
            ARRAY(SELECT DISTINCT unnest(task_categories) FROM datasets WHERE dataset_id=ANY(%s)),
            ARRAY(SELECT DISTINCT unnest(languages) FROM datasets WHERE dataset_id=ANY(%s)),
            ARRAY(SELECT DISTINCT unnest(tags) FROM datasets WHERE dataset_id=ANY(%s)),
            ARRAY(SELECT DISTINCT unnest(annotations_creators) FROM datasets WHERE dataset_id=ANY(%s)),
            'Dataset được gộp từ hai bộ nguồn. Xem nguồn tại mục liên kết dataset.',%s
        FROM datasets WHERE dataset_id=ANY(%s)""",
        (body.dataset_id, body.slug, body.pretty_name, actor_id, body.source_ids, body.source_ids,
         body.source_ids, body.source_ids, Jsonb(metadata), body.source_ids))
    # One active identity per hash; historical aliases still resolve old annotation filenames.
    connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
        original_name,original_path,landing_key,batch_id,attrs,ingested_at,ingest_date,discarded_at)
        SELECT gen_random_uuid(),a.content_sha256,%s,a.source_system,a.original_name,a.original_path,
            'dataset-merge/' || %s || '/' || a.alias_id::text,%s,
            a.attrs || jsonb_build_object('merge_source_dataset_id',a.dataset_id::text),a.ingested_at,a.ingest_date,
            CASE WHEN row_number() OVER (PARTITION BY a.content_sha256 ORDER BY
                (a.discarded_at IS NULL AND a.superseded_by IS NULL) DESC,
                (a.dataset_id=%s) DESC,a.ingested_at DESC,a.alias_id)=1 THEN NULL ELSE clock_timestamp() END
        FROM image_aliases a JOIN merge_images i ON i.dataset_id=a.dataset_id AND i.content_sha256=a.content_sha256""",
        (body.dataset_id, str(body.dataset_id), str(body.dataset_id), body.preferred_source_id))
    connection.execute("""DELETE FROM merge_labels other WHERE other.dataset_id<>%s AND EXISTS
        (SELECT 1 FROM merge_labels preferred WHERE preferred.dataset_id=%s
        AND preferred.content_sha256=other.content_sha256 AND preferred.task=other.task)""",
        (body.preferred_source_id, body.preferred_source_id))
    connection.execute("""CREATE TEMP TABLE merge_label_ids ON COMMIT DROP AS
        SELECT annotation_set_id,gen_random_uuid() AS new_id FROM merge_labels GROUP BY annotation_set_id""")
    connection.execute("""INSERT INTO annotation_sets(annotation_set_id,dataset_id,content_sha256,task,
        schema_version,annotation_format,media_type,source_system,original_name,original_path,landing_key,
        created_by,metadata,review_status,reviewed_by,reviewed_at,record_count,asset_reference_count,created_at)
        SELECT m.new_id,%s,s.content_sha256,s.task,s.schema_version,s.annotation_format,s.media_type,
            'dataset-merge',s.original_name,s.original_path,'dataset-merge/' || m.new_id::text,%s,
            jsonb_build_object('merge_source_dataset_id',s.dataset_id::text,
                'merge_source_annotation_set_id',s.annotation_set_id::text,'merge_source_metadata',s.metadata),
            s.review_status,s.reviewed_by,s.reviewed_at,s.record_count,
            (SELECT count(*) FROM merge_labels l WHERE l.annotation_set_id=s.annotation_set_id),s.created_at
        FROM annotation_sets s JOIN merge_label_ids m USING(annotation_set_id)""", (body.dataset_id, actor))
    connection.execute("""INSERT INTO annotation_set_assets(annotation_set_id,asset_index,content_sha256)
        SELECT m.new_id,(row_number() OVER (PARTITION BY m.new_id ORDER BY l.content_sha256)-1)::int,l.content_sha256
        FROM merge_labels l JOIN merge_label_ids m USING(annotation_set_id)""")
    connection.execute("""INSERT INTO annotation_reference_aliases(annotation_set_id,original_path,original_name,content_sha256)
        SELECT DISTINCT m.new_id,r.original_path,r.original_name,r.content_sha256
        FROM merge_label_ids m JOIN annotation_reference_aliases r USING(annotation_set_id)
        JOIN merge_labels l ON l.annotation_set_id=m.annotation_set_id AND l.content_sha256=r.content_sha256
        UNION
        SELECT DISTINCT m.new_id,a.original_path,a.original_name,a.content_sha256
        FROM merge_label_ids m JOIN annotation_sets s USING(annotation_set_id)
        JOIN merge_labels l ON l.annotation_set_id=s.annotation_set_id
        JOIN image_aliases a ON a.dataset_id=s.dataset_id AND a.content_sha256=l.content_sha256 AND a.ingested_at<=s.created_at
        WHERE NOT EXISTS (SELECT 1 FROM annotation_reference_aliases r WHERE r.annotation_set_id=s.annotation_set_id)""")
    connection.execute("INSERT INTO dataset_links(dataset_id,source_dataset_id) SELECT %s,unnest(%s::uuid[])",
        (body.dataset_id, body.source_ids))
    connection.execute("INSERT INTO audit_log(actor_id,action,dataset_id,detail) VALUES (%s,'dataset.merged',%s,%s)",
        (actor_id, body.dataset_id, Jsonb(metadata)))
