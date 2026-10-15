"""Upgrade legacy KIE objects to named native labels without inventing geometry."""

from typing import cast
from uuid import UUID
from copy import deepcopy

from pydantic import JsonValue, TypeAdapter

from storage_api.cvat_annotations import CVATAnnotations, CVATAnnotationError, CVATShape, CVATTag
from storage_api.cvat_fields import ensure_native_fields
from storage_api.cvat_sync import checkpoint_cvat
from storage_api.deps import StorageContext
from storage_client.document_labels import DocumentValue


def needs_field_migration(job_id: int) -> bool:
    from cvat.apps.engine import models
    return models.LabeledImage.objects.filter(job_id=job_id, label__name="KIE").exists() or \
        models.LabeledShape.objects.filter(job_id=job_id, label__name="KIE").exists()


def legacy_value(node: CVATShape | CVATTag, content_id: int) -> DocumentValue:
    values = [item["value"] for item in node.attributes if item.get("spec_id") == content_id]
    if len(values) != 1 or not isinstance(values[0], str):
        raise CVATAnnotationError(f"Legacy KIE object requires one content value: object_id={node.id}")
    value = DocumentValue.model_validate_json(values[0])
    if value.kind != "kie":
        raise CVATAnnotationError(f"KIE label contains another document kind: object_id={node.id}")
    return value


def migrate_job_fields(storage: StorageContext, dataset_id: UUID, job_id: int, actor: str) -> int:
    """The caller holds the Hub lock; the native update is atomic and keeps IDs."""
    from django.utils import timezone
    from cvat.apps.engine import models
    from cvat.apps.engine.serializers import LabeledDataSerializer
    from cvat.apps.dataset_manager.task import get_job_data, patch_job_data, PatchAction
    from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction

    job = models.Job.objects.select_related("segment__task__project").get(pk=job_id)
    task = job.segment.task
    labels = task.project.label_set if task.project_id is not None else task.label_set
    legacy = labels.filter(name="KIE").first()
    if legacy is None or not (models.LabeledImage.objects.filter(job=job, label=legacy).exists()
        or models.LabeledShape.objects.filter(job=job, label=legacy).exists()):
        return 0
    attribute = legacy.attributespec_set.get(name="content")
    checkpoint_cvat(storage, dataset_id, actor)
    with capacity_transaction():
        job = models.Job.objects.select_for_update().get(pk=job_id)
        models.Task.objects.select_for_update().get(pk=task.id)
        # CVAT's lazy point lists must be materialized before Pydantic reads them.
        raw = TypeAdapter(dict[str, JsonValue]).validate_python(deepcopy(get_job_data(job_id)))
        document = CVATAnnotations.model_validate(raw)
        values = {(kind, node.id): legacy_value(node, attribute.id)
            for kind, nodes in (("tags", document.tags), ("shapes", document.shapes))
            for node in nodes if node.label_id == legacy.id}
        ensure_native_fields(task.id, {value.key for value in values.values()})
        definitions = labels.all().prefetch_related("attributespec_set")
        targets = {spec.default_value: (label.id, spec.id, label.attributespec_set.get(name="content").id)
            for label in definitions for spec in label.attributespec_set.all() if spec.name == "kie_key"}
        changed: dict[str, JsonValue] = {"version": 0, "tracks": [], "shapes": [], "tags": []}
        count = 0
        for kind in ("tags", "shapes"):
            records = cast(list[dict[str, JsonValue]], raw[kind])
            output: list[JsonValue] = []
            for record in records:
                if record["label_id"] != legacy.id:
                    continue
                value = values[(kind, cast(int, record["id"]))]
                label_id, key_id, content_id = targets[value.key]
                output.append({**record, "label_id": label_id, "attributes": [
                    {"spec_id": key_id, "value": value.key}, {"spec_id": content_id, "value": value.value}]})
                count += 1
            changed[kind] = output
        serializer = LabeledDataSerializer(data=changed, context={"annotation_action": PatchAction.UPDATE})
        serializer.is_valid(raise_exception=True)
        patch_job_data(job_id, serializer.validated_data, PatchAction.UPDATE, db_job=job)
        models.Task.objects.filter(pk=task.id).update(updated_date=timezone.now())
    with storage.database.comparison_connection() as connection:
        connection.execute("UPDATE datasets SET working_generation=working_generation+1 WHERE dataset_id=%s", (dataset_id,))
    return count
