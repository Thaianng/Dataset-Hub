"""One persistent CVAT project per dataset, reconciled under its version lock."""

from uuid import UUID

from storage_api.cvat_client import CVATError, CVATLabel, configured_cvat
from storage_api.db.cvat import CVATProjectRow
from storage_api.deps import StorageContext


def ensure_project(storage: StorageContext, dataset_id: UUID, name: str, labels: list[str]) -> CVATProjectRow:
    """Group existing tasks without replacing their data or annotations."""
    client = configured_cvat()
    rows = storage.database.cvat_tasks(dataset_id)
    legacy_labels: dict[str, CVATLabel] = {}
    for row in rows:
        if client.task(row.task_id).project_id is None:
            for label in client.labels(row.task_id):
                if label.sublabels:
                    raise CVATError(f"Task {row.task_id}: migrate skeleton label {label.name!r} explicitly before grouping this dataset")
                previous = legacy_labels.get(label.name)
                if previous and (previous.type != label.type or [a.model_dump() for a in previous.attributes] != [a.model_dump() for a in label.attributes]):
                    raise CVATError(f"Dataset {dataset_id}: incompatible definitions for label {label.name!r} across tasks")
                legacy_labels[label.name] = label
    project = storage.database.cvat_project(dataset_id)
    if project is None:
        created = client.create_project(name)
        project = storage.database.create_cvat_project(dataset_id, created.id)
    else:
        client.project(project.project_id)
    existing = {label.name: label for label in client.project_labels(project.project_id)}
    for label_name, label in legacy_labels.items():
        target = existing.get(label_name)
        if target and (target.type != label.type or [a.model_dump() for a in target.attributes] != [a.model_dump() for a in label.attributes]):
            raise CVATError(f"Project {project.project_id}: label {label_name!r} is incompatible with the existing task")
    missing = sorted((set(labels) | set(legacy_labels)) - set(existing))
    if missing:
        client.request("PATCH", f"projects/{project.project_id}", {"labels": [
            legacy_labels[label].model_dump(mode="json", exclude={"id", "sublabels"})
            if label in legacy_labels else {"name": label}
            for label in missing
        ]})
    for row in rows:
        task = client.task(row.task_id)
        if task.project_id is None:
            client.move_task(task.id, project.project_id)
        elif task.project_id != project.project_id:
            raise CVATError(f"Dataset {dataset_id}: task {task.id} belongs to project {task.project_id}, expected {project.project_id}")
    return project
