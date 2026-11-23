"""Separate class definitions from existing image annotations during provisioning."""

from uuid import UUID
from pydantic import BaseModel, ConfigDict

from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.cvat_client import CVATLabel, configured_cvat
from storage_api.deps import StorageContext
from storage_api.task_contracts import CVAT_FORMATS


RESERVED_LABELS = frozenset({"OCR", "KIE", "QA"})
KIE_TASK = "key-information-extraction"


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
