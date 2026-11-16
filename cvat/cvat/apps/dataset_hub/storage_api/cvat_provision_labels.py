"""Separate class definitions from existing image annotations during provisioning."""

from uuid import UUID
from pydantic import BaseModel, ConfigDict

from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.cvat_client import configured_cvat
from storage_api.deps import StorageContext
from storage_api.task_contracts import CVAT_FORMATS


def builtin_labels(task: str) -> list[str]:
    if task == "text-recognition":
        return ["OCR"]
    if task in {"key-information-extraction", "visual-question-answering"}:
        return ["KIE", "QA"]
    return []


class ProvisionLabelOptions(BaseModel):
    model_config = ConfigDict(frozen=True)
    task_categories: list[str]
    configured_labels: list[str]
    has_annotation_sources: bool
    builtin_labels: dict[str, list[str]]


def label_options(storage: StorageContext, dataset_id: UUID) -> ProvisionLabelOptions:
    dataset = storage.database.dataset(dataset_id)
    if dataset is None:
        raise CVATAnnotationError(f"Dataset does not exist: dataset_id={dataset_id}")
    project = storage.database.cvat_project(dataset_id)
    labels = configured_cvat().project_labels(project.project_id) if project is not None else []
    return ProvisionLabelOptions(task_categories=dataset["task_categories"],
        configured_labels=sorted(label.name for label in labels if label.name not in {"KIE", "QA", "OCR"}
            and not any(attribute.name == "kie_key" for attribute in label.attributes)),
        has_annotation_sources=dataset["n_annotation_sets"] > 0,
        builtin_labels={task: builtin_labels(task) for task in CVAT_FORMATS})


def validate_label_names(storage: StorageContext, dataset_id: UUID, task: str, labels: list[str]) -> None:
    if any(not label.strip() or label != label.strip() for label in labels):
        raise CVATAnnotationError(f"Class names must be non-empty and trimmed: dataset_id={dataset_id}, task={task!r}")
    if labels or builtin_labels(task):
        return
    options = label_options(storage, dataset_id)
    if not options.configured_labels and not options.has_annotation_sources:
        raise CVATAnnotationError(f"Specify non-empty label names: dataset_id={dataset_id}, task={task!r}. "
            "Images may be unlabeled. Enter class names such as Table and Paragraph in the job creation form.")
