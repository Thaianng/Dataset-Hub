"""Apply schemas to bulk KIE uploads while preserving answers and page identity."""

from storage_api.annotation_normalize import JSON_OBJECT, JSON_OBJECTS, json_bytes
from storage_api.coco_validation import validate_coco
from storage_api.errors import AnnotationValidationError
from pydantic import JsonValue
from storage_client.kie_schema import DatasetKieSchemas, KieSchema


def document_schema(annotation: dict[str, JsonValue], schemas: DatasetKieSchemas) -> KieSchema:
    source = annotation.get("source_record")
    schema_id = source.get("schema_id") if isinstance(source, dict) else annotation.get("schema_id")
    if isinstance(schema_id, str) and schema_id in schemas.schemas:
        return schemas.schemas[schema_id]
    if schemas.default is not None:
        return schemas.default
    scope = annotation.get("document_scope")
    raise AnnotationValidationError(
        f"No KIE schema matches document: document_scope={scope}, schema_id={schema_id!r}; "
        "add this schema_id to schemas or supply a default schema")


def with_dataset_schemas(content: bytes, schemas: DatasetKieSchemas) -> bytes:
    document = JSON_OBJECT.validate_json(content)
    annotations = JSON_OBJECTS.validate_python(document["annotations"])
    updated = json_bytes({**document, "annotations": [
        {**annotation, "kie_schema": document_schema(annotation, schemas).model_dump(mode="json", exclude_none=True)}
        if isinstance(annotation.get("document_scope"), dict) else annotation for annotation in annotations
    ]})
    validate_coco(updated)
    return updated


def fill_document_schemas(content: bytes, schemas: DatasetKieSchemas) -> bytes:
    """Explicit document schemas take precedence over the dataset upload default."""
    document = JSON_OBJECT.validate_json(content)
    annotations = JSON_OBJECTS.validate_python(document["annotations"])
    updated = json_bytes({**document, "annotations": [
        {**annotation, "kie_schema": document_schema(annotation, schemas).model_dump(mode="json", exclude_none=True)}
        if isinstance(annotation.get("document_scope"), dict) and annotation.get("kie_schema") is None
        else annotation for annotation in annotations
    ]})
    validate_coco(updated)
    return updated
