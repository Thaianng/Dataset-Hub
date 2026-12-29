"""Separate class definitions from existing image annotations during provisioning."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from pydantic_core import from_json

from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.cvat_client import CVATLabel, configured_cvat
from storage_api.deps import StorageContext
from storage_api.task_contracts import CVAT_FORMATS, Classification


RESERVED_LABELS = frozenset({"OCR", "KIE", "QA"})
KIE_TASK = "key-information-extraction"
# These tasks name their classes themselves (fields, OCR, QA) rather than taking them from prelabels.
CLOSED_SET_EXEMPT = frozenset({KIE_TASK, "text-recognition", "visual-question-answering"})


def builtin_labels(task: str) -> list[str]:
    """Only whole-image transcriptions and answers need a reserved label; KIE fields are named by the user."""
    if task == "text-recognition":
        return ["OCR"]
    if task == "visual-question-answering":
        return ["QA"]
    return []


def kie_field_names(task: str, labels: list[str]) -> frozenset[str]:
    """Classes entered for a KIE task are field names; a reserved name keeps its legacy label."""
    return frozenset(labels) - RESERVED_LABELS if task == KIE_TASK else frozenset()


def is_kie_field(label: CVATLabel) -> bool:
    return any(attribute.name == "kie_key" for attribute in label.attributes)


class ProvisionLabelOptions(BaseModel):
    model_config = ConfigDict(frozen=True)
    task_categories: list[str]
    configured_labels: list[str]
    kie_fields: list[str]
    has_annotation_sources: bool
    builtin_labels: dict[str, list[str]]


def label_options(storage: StorageContext, dataset_id: UUID) -> ProvisionLabelOptions:
    dataset = storage.database.dataset(dataset_id)
    if dataset is None:
        raise CVATAnnotationError(f"Dataset does not exist: dataset_id={dataset_id}")
    project = storage.database.cvat_project(dataset_id)
    labels = configured_cvat().project_labels(project.project_id) if project is not None else []
    return ProvisionLabelOptions(task_categories=dataset["task_categories"],
        configured_labels=sorted(label.name for label in labels if label.name not in RESERVED_LABELS and not is_kie_field(label)),
        kie_fields=sorted(label.name for label in labels if is_kie_field(label)),
        has_annotation_sources=dataset["n_annotation_sets"] > 0,
        builtin_labels={task: builtin_labels(task) for task in CVAT_FORMATS})


def file_classes(content: bytes, annotation_format: str) -> set[str]:
    """Classes one label file declares: COCO lists them in ``categories``, record files only name them row by row."""
    if annotation_format == "jsonl":
        return {name for line in content.splitlines() if line.strip()
            for name in Classification.model_validate_json(line).labels}
    if annotation_format != "coco":
        return set()
    document = from_json(content)
    categories = [value for value in document.get("categories") or [] if isinstance(value, dict)]
    used = {value.get("category_id") for value in document.get("annotations") or [] if isinstance(value, dict)}
    parents = {value.get("supercategory") for value in categories}
    # Roboflow also lists the parent of the real classes as a class of its own; it is not one unless a box uses it.
    return {value["name"] for value in categories if isinstance(value.get("name"), str) and value["name"].strip()
        and (value.get("id") in used or value["name"] not in parents)}


def declared_classes(storage: StorageContext, dataset_id: UUID) -> set[str]:
    """The classes the dataset's working label files declare, under the names CVAT shows.

    Only the file headers matter, so every image is covered without reading the labels image by image."""
    files = storage.database.working_annotation_files(dataset_id, sorted(set(CVAT_FORMATS) - CLOSED_SET_EXEMPT))

    def read(file: tuple[str, str, str, str, str, int]) -> set[str]:
        _, annotation_format, bucket, key, digest, size = file
        return file_classes(storage.s3.read_annotation_preview(bucket, key, storage.settings.max_annotation_bytes,
            "MAX_ANNOTATION_BYTES", digest, size), annotation_format)

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="label-classes") as executor:
        names = set().union(*executor.map(read, files))
    aliases = storage.database.cvat_label_aliases(dataset_id)
    return {target for name in names - RESERVED_LABELS if (target := aliases.get(name, name)) is not None}


def validate_label_names(storage: StorageContext, dataset_id: UUID, task: str, labels: list[str]) -> None:
    if any(not label.strip() or label != label.strip() for label in labels):
        raise CVATAnnotationError(f"Class names must be non-empty and trimmed: dataset_id={dataset_id}, task={task!r}")
    if labels or builtin_labels(task):
        return
    options = label_options(storage, dataset_id)
    existing = options.kie_fields if task == KIE_TASK else options.configured_labels
    if not existing and not options.has_annotation_sources:
        raise CVATAnnotationError(f"Specify non-empty label names: dataset_id={dataset_id}, task={task!r}. " +
            ("Enter the KIE field names, such as so_tien and ngay_cap, in the job creation form."
            if task == KIE_TASK else "Images may be unlabeled. Enter class names such as Table and Paragraph in the job creation form."))
