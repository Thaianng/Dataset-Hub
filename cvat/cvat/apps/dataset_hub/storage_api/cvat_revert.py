"""Restore managed CVAT shapes in one native database transaction."""

from dataclasses import dataclass
import json

from pydantic import BaseModel, ConfigDict, JsonValue

from storage_api.coco_document import CocoAnnotation, CocoCategory, CocoDocument, CocoImage
from storage_api.cvat_annotations import CVATAnnotationError, CVATDataMeta, CVATFrame, coco_to_annotations, frame_hash
from storage_api.cvat_attributes import RESERVED_ATTRIBUTES, AttributeDefinition, AttributeValueError, merged_definitions
from storage_api.db.cvat import CVATTaskRow
from storage_api.workspace_models import ImageLabels
from storage_api.task_contracts import CVAT_FORMATS, Classification, ImageText, VisualQA
from storage_client.document_labels import DocumentField


class NamedAnnotation(CocoAnnotation):
    category_name: str


class ImageCOCO(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    annotations: list[NamedAnnotation]


def entry_definitions(entries: list[ImageLabels]) -> dict[str, list[AttributeDefinition]]:
    """One attribute definition list per label across the annotation sets being sent to CVAT."""
    try:
        return merged_definitions([entry.attribute_definitions for entry in entries])
    except AttributeValueError as error:
        raise CVATAnnotationError(str(error)) from error


def editable_image_labels(entries: list[ImageLabels]) -> list[ImageLabels]:
    """CVAT owns its supported task scopes; other labels stay in the Hub workspace."""
    return [entry for entry in entries if entry.task in CVAT_FORMATS]


def record_attributes(label: object) -> dict[str, JsonValue] | None:
    """The ``attributes`` object a CVAT sync stores on JSONL rows (classification: per class); CSV holds it as JSON text."""
    if not isinstance(label, dict) or label.get("attributes") in (None, ""):
        return None
    raw = label["attributes"]
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as error:
            raise CVATAnnotationError("Record attributes must be a JSON object") from error
    if not isinstance(raw, dict):
        raise CVATAnnotationError("Record attributes must be an object")
    return raw


def image_label_document(entry: ImageLabels, digest: str) -> CocoDocument:
    """Use the same lossless import conversion for assignment and version restore."""
    if entry.annotation_format in {"jsonl", "csv"}:
        values = record_attributes(entry.label)
        if entry.task == "text-recognition":
            text = ImageText.model_validate(entry.label).text
            annotations = [CocoAnnotation(id=0, image_id=0, category_id=0, text=text, attributes=values)]
            categories = [CocoCategory(id=0, name="OCR")]
        elif entry.task == "image-classification":
            raw = entry.label
            if entry.annotation_format == "csv" and isinstance(raw, dict) and isinstance(raw.get("labels"), str):
                raw = {**raw, "labels": json.loads(raw["labels"])}
            labels = Classification.model_validate(raw).labels
            if any(name in {"OCR", "KIE", "QA"} for name in labels):
                raise CVATAnnotationError("Classification classes OCR, KIE and QA are reserved; rename these classes before CVAT assignment")
            per_label = values or {}
            if any(not isinstance(item, dict) for item in per_label.values()):
                raise CVATAnnotationError("Classification attributes must map each class to an object of attribute values")
            annotations = [CocoAnnotation(id=index, image_id=0, category_id=index, label_task="image-classification",
                attributes=per_label.get(name)) for index, name in enumerate(labels)]
            categories = [CocoCategory(id=index, name=name) for index, name in enumerate(labels)]
        elif entry.task == "visual-question-answering":
            record = VisualQA.model_validate(entry.label)
            annotations = [CocoAnnotation(id=0, image_id=0, category_id=0, text=record.answer,
                document_annotation=DocumentField(kind="qa", key=record.question), attributes=values)]
            categories = [CocoCategory(id=0, name="QA")]
        else:
            raise CVATAnnotationError(f"No editable CVAT representation: task={entry.task}, format={entry.annotation_format}; see the task upload contract")
    elif entry.annotation_format == "coco":
        parsed = ImageCOCO.model_validate(entry.label)
        annotations = [value.model_copy(update={"image_id": 0, "category_id": index,
            **({"label_task": "image-classification"} if entry.task == "image-classification" else {})}) for index, value in enumerate(parsed.annotations)]
        annotations = [value for value in annotations if value.document_scope is None]
        categories = [CocoCategory(id=index, name=value.category_name) for index, value in enumerate(parsed.annotations)]
    else:
        raise CVATAnnotationError(f"Cannot edit task={entry.task}, format={entry.annotation_format} in CVAT; upload its recommended template format")
    return CocoDocument(images=[CocoImage(id=0, file_name=digest, hub_orientation=entry.image_orientation)],
        annotations=annotations, categories=categories)


@dataclass(frozen=True)
class TaskRevert:
    task_id: int
    task: str
    frames: list[CVATFrame]
    documents: list[CocoDocument]
    categories: list[str]
    hashes: set[str]
    approved_hashes: set[str]
    definitions: dict[str, list[AttributeDefinition]]


def native_meta(task_id: int) -> CVATDataMeta:
    """Internal operations read native metadata while public editors are locked."""
    from cvat.apps.engine import models
    task = models.Task.objects.select_related("data").filter(pk=task_id).first()
    if task is None or task.data_id is None:
        raise CVATAnnotationError(f"CVAT task has no uploaded data: task_id={task_id}")
    if task.media_type != "image" or task.mode != "annotation":
        raise CVATAnnotationError(f"Dataset Hub requires an image annotation task: task_id={task_id}, media_type={task.media_type}, mode={task.mode}")
    images = task.data.images.order_by("frame")
    return CVATDataMeta(frames=[CVATFrame(name=image.path, width=image.width, height=image.height,
        orientation=image.hub_orientation) for image in images],
        deleted_frames=task.data.deleted_frames)


def apply_label_aliases(documents: list[CocoDocument], aliases: dict[str, str | None]) -> list[CocoDocument]:
    """Show each class under its CVAT name: rename aliased classes, drop the ones aliased to nothing.

Classes that end up with the same name share one category, so a renamed class and its target are one label."""
    if not aliases:
        return documents
    result: list[CocoDocument] = []
    for document in documents:
        names = {category.id: aliases.get(category.name, category.name) for category in document.categories}
        if all(names[category.id] == category.name for category in document.categories):
            result.append(document)
            continue
        identifiers: dict[str, int] = {}
        for category in document.categories:
            name = names[category.id]
            if name is not None and name not in identifiers:
                identifiers[name] = category.id
        result.append(document.model_copy(update={
            "categories": [CocoCategory(id=identifier, name=name) for name, identifier in identifiers.items()],
            "annotations": [annotation.model_copy(update={"category_id": identifiers[names[annotation.category_id]]})
                for annotation in document.annotations
                if names.get(annotation.category_id, "") is not None and annotation.category_id in names],
        }))
    return result


def prepare_tasks(rows: list[CVATTaskRow], labels: dict[str, list[ImageLabels]],
                  aliases: dict[str, str | None] | None = None) -> list[TaskRevert]:
    plans: list[TaskRevert] = []
    for row in rows:
        if not row.ready:
            raise CVATAnnotationError(f"Finish uploading CVAT task {row.task_id} before reverting")
        meta = native_meta(row.task_id)
        hashes = {frame_hash(frame.name) for frame in meta.frames} & labels.keys()
        documents: list[CocoDocument] = []
        approved: set[str] = set()
        chosen: list[ImageLabels] = []
        for digest in sorted(hashes):
            entries = editable_image_labels(labels[digest])
            if entries and all(entry.review_status == "accepted" for entry in entries):
                approved.add(digest)
            for entry in entries:
                documents.extend(apply_label_aliases([image_label_document(entry, digest)], aliases or {}))
            chosen.extend(entries)
        definitions = entry_definitions(chosen)
        categories = sorted({category.name for document in documents for category in document.categories})
        coco_to_annotations(documents, {digest: digest for digest in hashes}, meta.frames,
            {name: index for index, name in enumerate(categories)}, row.task, {name: index for index, name in enumerate(categories)}, {},
            {name: {item.name: (index, item) for index, item in enumerate(items)} for name, items in definitions.items()})
        plans.append(TaskRevert(row.task_id, row.task, meta.frames, documents, categories, hashes, approved, definitions))
    return plans


def native_custom_specs(labels, definitions: dict[str, list[AttributeDefinition]]) -> dict[str, dict[str, tuple[int, AttributeDefinition]]]:
    """Add the attribute specs a restored version needs (never changing existing ones) and return all custom specs."""
    from cvat.apps.engine import models
    custom: dict[str, dict[str, tuple[int, AttributeDefinition]]] = {}
    for label in labels:
        for definition in definitions.get(label.name, []):
            models.AttributeSpec.objects.get_or_create(label=label, name=definition.name, defaults={
                "mutable": definition.mutable, "input_type": definition.input_type,
                "default_value": definition.default_value, "values": "\n".join(definition.values)})
        specs = [spec for spec in label.attributespec_set.order_by("id") if spec.name not in RESERVED_ATTRIBUTES]
        if specs:
            try:
                custom[label.name] = {spec.name: (spec.id, AttributeDefinition(name=spec.name, input_type=spec.input_type,
                    mutable=spec.mutable, default_value=spec.default_value, values=spec.values.split("\n") if spec.values else []))
                    for spec in specs}
            except ValueError as error:
                raise CVATAnnotationError(f"Label {label.name!r}: CVAT attribute is invalid: {error}") from error
    return custom


def apply_native_tasks(plans: list[TaskRevert]) -> None:
    from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction
    with capacity_transaction():
        restore_native_tasks(plans)


def restore_native_tasks(plans: list[TaskRevert]) -> None:
    """Called inside the native atomic transaction while the Hub workspace is locked."""
    from django.utils import timezone
    from cvat.apps.dataset_manager.formats.utils import get_label_color
    from cvat.apps.engine import models
    from cvat.apps.engine.serializers import JobWriteSerializer, LabeledDataSerializer
    from cvat.apps.dataset_manager.task import JobAnnotation, PatchAction, put_job_data

    for plan in plans:
        task = models.Task.objects.select_for_update().get(pk=plan.task_id)
        data = models.Data.objects.select_for_update().get(pk=task.data_id)
        labels = task.project.label_set if task.project_id is not None else task.label_set
        field_categories = {category.name for document in plan.documents for category in document.categories
            if any(annotation.category_id == category.id and annotation.document_annotation is not None
                and annotation.document_annotation.kind == "kie" for annotation in document.annotations)}
        object_categories = {category.name for document in plan.documents for category in document.categories
            if any(annotation.category_id == category.id and (annotation.document_annotation is None
                or annotation.document_annotation.kind != "kie") for annotation in document.annotations)}
        for category in plan.categories:
            if category not in field_categories or category in object_categories:
                labels.get_or_create(name=category, defaults={"type": "any", "color": get_label_color(category, [label.color for label in labels.all()])})
        from storage_api.cvat_fields import document_keys, ensure_native_fields
        fields = ensure_native_fields(plan.task_id, document_keys(plan.documents))
        text_categories = {category.name for document in plan.documents for category in document.categories
            if any(annotation.category_id == category.id and (annotation.text is not None or annotation.document_annotation is not None) for annotation in document.annotations)}
        attributes: dict[str, int] = {}
        for label in labels.all():
            if label.name in text_categories or label.name in fields:
                attribute, _ = models.AttributeSpec.objects.get_or_create(label=label, name="content",
                    defaults={"mutable": True, "input_type": "text", "default_value": "", "values": ""})
                if attribute.input_type != "text" or not attribute.mutable:
                    raise CVATAnnotationError(f"Label {label.name!r}: content must be mutable text")
                attributes[label.name] = attribute.id
        custom = native_custom_specs(labels.all(), plan.definitions)
        converted = coco_to_annotations(plan.documents, {digest: digest for digest in plan.hashes}, plan.frames,
            {label.name: label.id for label in labels.all()}, plan.task, attributes, fields, custom)
        data.deleted_frames = [index for index, frame in enumerate(plan.frames) if frame_hash(frame.name) not in plan.hashes]
        data.save(update_fields=["deleted_frames"])
        jobs = JobAnnotation.add_prefetch_info(models.Job.objects.filter(segment__task_id=plan.task_id, type="annotation", hub_retired=False)).select_for_update(of=("self",))
        for job in jobs:
            from cvat.apps.dataset_hub.job_frames import relative_frames
            included = relative_frames(job)
            serializer = LabeledDataSerializer(data={"version": 0, "tracks": [],
                "tags": [tag.model_dump(mode="json", exclude_none=True) for tag in converted.tags if tag.frame in included],
                "shapes": [shape.model_dump(mode="json", exclude_none=True) for shape in converted.shapes if shape.frame in included]},
                context={"annotation_action": PatchAction.CREATE})
            serializer.is_valid(raise_exception=True)
            put_job_data(job.id, serializer.validated_data, db_job=job)
            selected = {frame_hash(frame.name) for index, frame in enumerate(plan.frames)
                if index in included} & plan.hashes
            approved = bool(selected) and selected <= plan.approved_hashes
            models.HubJobReview.objects.filter(job=job).delete()
            review = JobWriteSerializer(job, data={"stage": "acceptance" if approved else "annotation",
                "state": "completed" if approved else "in progress"}, partial=True, context={"hub_version_restore": True})
            review.is_valid(raise_exception=True)
            review.save()
        task.updated_date = timezone.now()
        task.save(update_fields=["updated_date"])
