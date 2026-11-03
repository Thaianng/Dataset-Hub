"""Stage document schema revisions without publishing a partial workspace update."""

from uuid import UUID, uuid5

from storage_api.annotation import commit_annotation
from storage_api.db.annotations import AnnotationSetRow
from storage_api.deps import StorageContext
from storage_api.kie_schema import with_dataset_schemas
from storage_api.models import AnnotationCommitRequest
from storage_client.kie_schema import DatasetKieSchemas


def stage_dataset_schemas(storage: StorageContext, dataset_id: UUID, update_id: UUID,
                         rows: list[AnnotationSetRow], schemas: DatasetKieSchemas, actor: str) -> list[UUID]:
    identifiers: list[UUID] = []
    for row in rows:
        if row.task != "key-information-extraction" or row.metadata.get("label_scope") != "document":
            continue
        row = storage.database.annotation_set(row.annotation_set_id)
        if row is None:
            raise ValueError(f"KIE revision disappeared while preparing schema: dataset_id={dataset_id}")
        content = storage.s3.read_annotation_preview(row.s3_bucket, row.s3_key, storage.settings.max_annotation_bytes,
            "MAX_ANNOTATION_BYTES", row.content_sha256, row.size_bytes)
        updated = with_dataset_schemas(content, schemas)
        identifier = uuid5(update_id, str(row.annotation_set_id))
        key = f"{storage.s3.raw_root}workspace-schema/{identifier}.json"
        storage.s3.put_landing(key, updated, "application/json")
        result = commit_annotation(storage.s3, storage.database, AnnotationCommitRequest(
            annotation_set_id=identifier, dataset_id=dataset_id, task=row.task, annotation_format="coco",
            media_type="application/json", source_system="workspace-schema", original_name=f"kie-schema-{identifier}.coco.json",
            landing_key=key, created_by=actor, assets=row.assets,
            metadata={"schema_source_annotation_set_id": str(row.annotation_set_id), "kie_schema_staged": True}),
            storage.settings.max_annotation_bytes, row.review_status)
        identifiers.append(result.annotation_set.annotation_set_id)
    return identifiers
