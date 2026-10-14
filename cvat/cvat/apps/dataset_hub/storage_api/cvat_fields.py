"""Represent KIE keys as native object labels while keeping their full identity."""

import hashlib

from storage_api.coco_to_labelstudio import CocoDocument
from storage_api.cvat_content import CVATField
from storage_api.cvat_client import CVATError
from storage_client.document_labels import DocumentField


def document_keys(documents: list[CocoDocument]) -> set[str]:
    return {annotation.document_annotation.key for document in documents for annotation in document.annotations
        if annotation.document_annotation is not None and annotation.document_annotation.kind == "kie"}


def field_label_name(key: str, existing: set[str], maximum: int) -> str:
    """Use the field name on screen; disambiguate collisions without changing the key."""
    leaf = key.rsplit(".", 1)[-1].strip() or key
    if len(leaf) <= maximum and leaf not in existing:
        return leaf
    suffix = " · " + hashlib.sha256(key.encode()).hexdigest()[:10]
    name = leaf[:maximum - len(suffix)] + suffix
    if name in existing:
        raise CVATError(f"Cannot create a unique native label for KIE key={key!r}, name={name!r}")
    return name


def ensure_native_fields(task_id: int, keys: set[str]) -> dict[str, CVATField]:
    """The caller holds the dataset lock and a native database transaction."""
    from django.db import transaction
    from cvat.apps.engine import models
    from cvat.apps.dataset_manager.formats.utils import get_label_color

    with transaction.atomic():
        task = models.Task.objects.get(pk=task_id)
        labels = task.project.label_set if task.project_id is not None else task.label_set
        definitions: dict[str, CVATField] = {}
        for label in labels.all().prefetch_related("attributespec_set"):
            for attribute in label.attributespec_set.all():
                if attribute.name != "kie_key":
                    continue
                key = DocumentField(kind="kie", key=attribute.default_value).key
                if attribute.mutable or attribute.input_type != "text" or key in {field.key for field in definitions.values()}:
                    raise CVATError(f"Invalid or duplicate native KIE definition: label_id={label.id}, key={key!r}")
                definitions[label.name] = CVATField(key=key, attribute_id=attribute.id)
        existing = {label.name for label in labels.all()}
        known = {field.key for field in definitions.values()}
        maximum = models.Label._meta.get_field("name").max_length
        for key in sorted(keys - known):
            leaf = key.rsplit(".", 1)[-1].strip() or key
            candidate = labels.filter(name=leaf, type="any").first()
            reusable = candidate is not None and set(candidate.attributespec_set.values_list("name", flat=True)) <= {"content"} and not any(
                model.objects.filter(label=candidate).exists() for model in
                (models.LabeledImage, models.LabeledShape, models.LabeledTrack, models.LabeledInterval))
            if reusable:
                label = candidate
                name = label.name
            else:
                name = field_label_name(key, existing, maximum)
                label = labels.create(name=name, type="any", color=get_label_color(name, [label.color for label in labels.all()]))
            attribute = models.AttributeSpec.objects.create(label=label, name="kie_key", mutable=False,
                input_type="text", default_value=key, values="")
            content, _ = models.AttributeSpec.objects.get_or_create(label=label, name="content",
                defaults={"mutable": True, "input_type": "text", "default_value": "", "values": ""})
            if not content.mutable or content.input_type != "text":
                raise CVATError(f"KIE label {name!r}: content must be mutable text")
            definitions[name] = CVATField(key=key, attribute_id=attribute.id)
            existing.add(name)
        return definitions
