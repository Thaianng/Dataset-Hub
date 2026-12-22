"""Map editable content and named KIE fields to native CVAT label attributes."""

from dataclasses import dataclass

from storage_client.document_labels import DocumentField

from storage_api.cvat_client import CVATError, CVATLabel, configured_cvat
from storage_api.cvat_attributes import AttributeDefinition


@dataclass(frozen=True)
class CVATField:
    key: str
    attribute_id: int


def named_fields(labels: list[CVATLabel]) -> dict[str, CVATField]:
    fields: dict[str, CVATField] = {}
    keys: set[str] = set()
    for label in labels:
        for attribute in label.attributes:
            if attribute.name != "kie_key":
                continue
            if attribute.mutable or attribute.input_type != "text":
                raise CVATError(f"Label {label.name!r}: kie_key must be an immutable text attribute")
            field = DocumentField(kind="kie", key=attribute.default_value)
            if field.key in keys:
                raise CVATError(f"Multiple CVAT labels represent KIE field {field.key!r}")
            keys.add(field.key)
            fields[label.name] = CVATField(key=field.key, attribute_id=attribute.id)
    return fields


def content_attributes(labels: list[CVATLabel]) -> dict[str, int]:
    result: dict[str, int] = {}
    for label in labels:
        for attribute in label.attributes:
            if attribute.name == "content":
                if attribute.input_type != "text" or not attribute.mutable:
                    raise CVATError(f"Label {label.name!r}: content must be a mutable text attribute")
                result[label.name] = attribute.id
    return result


def unused_classes(labels: list[CVATLabel]) -> set[str]:
    """Classes without any saved annotation: giving them an attribute cannot change stored labels or their reviews."""
    from cvat.apps.engine.models import LabeledImage, LabeledShape, LabeledTrack
    identifiers = [label.id for label in labels]
    used = {identifier for model in (LabeledImage, LabeledShape, LabeledTrack)
        for identifier in model.objects.filter(label_id__in=identifiers).values_list("label_id", flat=True).distinct()}
    return {label.name for label in labels if label.id not in used}


def ensure_content_attributes(task_id: int, categories: set[str]) -> dict[str, int]:
    client = configured_cvat()
    labels = client.labels(task_id)
    existing = content_attributes(labels)
    for label in labels:
        if label.name in categories and label.name not in existing:
            client.request("PATCH", f"labels/{label.id}", {"attributes": [
                {**attribute.model_dump(mode="json"), "id": attribute.id} for attribute in label.attributes
            ] + [{"name": "content", "mutable": True, "input_type": "text", "default_value": "", "values": []}]})
    return content_attributes(client.labels(task_id))


def ensure_custom_attributes(task_id: int, definitions: dict[str, list[AttributeDefinition]]) -> list[CVATLabel]:
    """Add the dataset's custom attribute specs that the task's CVAT labels lack; existing specs are never changed."""
    client = configured_cvat()
    labels = client.labels(task_id)
    changed = False
    for label in labels:
        present = {attribute.name for attribute in label.attributes}
        missing = [definition for definition in definitions.get(label.name, []) if definition.name not in present]
        if missing:
            client.request("PATCH", f"labels/{label.id}", {"attributes": [
                {**attribute.model_dump(mode="json"), "id": attribute.id} for attribute in label.attributes
            ] + [definition.model_dump(mode="json") for definition in missing]})
            changed = True
    return client.labels(task_id) if changed else labels
