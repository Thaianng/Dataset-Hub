"""One persistent CVAT project per dataset, reconciled under its version lock."""

from uuid import UUID

from storage_api.cvat_client import CVATError, CVATLabel, CVATRequestError, configured_cvat
from storage_api.db.cvat import CVATProjectRow
from storage_api.deps import StorageContext


def task_projects(task_ids: list[int]) -> dict[int, int | None]:
    """CVAT project of each task that still exists, read from CVAT's own tables in one query.

    Hub runs inside the CVAT server, so this replaces one HTTP request per task (minutes on large datasets)."""
    from cvat.apps.engine.models import Task

    return dict(Task.objects.filter(pk__in=task_ids).values_list("pk", "project_id"))


def reconcile_missing_tasks(storage: StorageContext, dataset_id: UUID) -> None:
    """Verify remote task absence under the caller's dataset lock before unlinking."""
    rows = storage.database.cvat_tasks(dataset_id)
    present = task_projects([row.task_id for row in rows])
    for row in rows:
        if row.task_id not in present:
            storage.database.record_audit(None, "cvat.task_deleted_externally", dataset_id, {
                "task_id": row.task_id, "last_synced_at": row.synced_at.isoformat() if row.synced_at else None,
            })
            storage.database.delete_cvat_task_mapping(row.task_id)


def label_payload(name: str, fields: frozenset[str]) -> dict[str, object]:
    """A KIE field is a label whose fixed kie_key names the field and whose content holds the value."""
    if name not in fields:
        return {"name": name}
    return {"name": name, "type": "any", "attributes": [
        {"name": "kie_key", "mutable": False, "input_type": "text", "default_value": name, "values": []},
        {"name": "content", "mutable": True, "input_type": "text", "default_value": "", "values": []},
    ]}


def ensure_provision_project(storage: StorageContext, dataset_id: UUID, name: str, labels: list[str],
                             fields: frozenset[str] = frozenset()) -> CVATProjectRow:
    """Extend a reconciled project without re-reading every task for every new batch.

An existing label keeps its definition: an ordinary class is never promoted to a KIE field."""
    project = storage.database.cvat_project(dataset_id)
    if project is None:
        return ensure_project(storage, dataset_id, name, labels, fields)
    client = configured_cvat()
    try:
        client.project(project.project_id)
    except CVATRequestError as error:
        if error.status_code != 404:
            raise
        return ensure_project(storage, dataset_id, name, labels, fields)
    existing = {label.name for label in client.project_labels(project.project_id)}
    missing = sorted(set(labels) - existing)
    if missing:
        client.request("PATCH", f"projects/{project.project_id}", {"labels": [label_payload(label, fields) for label in missing]})
    return project


def ensure_project(storage: StorageContext, dataset_id: UUID, name: str, labels: list[str],
                   fields: frozenset[str] = frozenset()) -> CVATProjectRow:
    """Group existing tasks without replacing their data or annotations."""
    client = configured_cvat()
    if storage.database.cvat_assignment_deletion(dataset_id) is not None:
        raise CVATError("Assignment deletion is pending; resume deletion before creating a project")
    reconcile_missing_tasks(storage, dataset_id)
    rows = storage.database.cvat_tasks(dataset_id)
    legacy_labels: dict[str, CVATLabel] = {}
    # reconcile_missing_tasks just unlinked every task CVAT no longer has.
    for task_id, project_id in sorted(task_projects([row.task_id for row in rows]).items()):
        if project_id is None:
            for label in client.labels(task_id):
                if label.sublabels:
                    raise CVATError(f"Task {task_id}: migrate skeleton label {label.name!r} explicitly before grouping this dataset")
                previous = legacy_labels.get(label.name)
                if previous and (previous.type != label.type or [a.model_dump() for a in previous.attributes] != [a.model_dump() for a in label.attributes]):
                    raise CVATError(f"Dataset {dataset_id}: incompatible definitions for label {label.name!r} across tasks")
                legacy_labels[label.name] = label
    rows = storage.database.cvat_tasks(dataset_id)
    project = storage.database.cvat_project(dataset_id)
    if project is None:
        created = client.create_project(name)
        project = storage.database.create_cvat_project(dataset_id, created.id)
    else:
        try:
            client.project(project.project_id)
        except CVATRequestError as error:
            if error.status_code != 404:
                raise
            storage.database.delete_cvat_project_mapping(dataset_id)
            created = client.create_project(name)
            project = storage.database.create_cvat_project(dataset_id, created.id)
    existing = {label.name: label for label in client.project_labels(project.project_id)}
    for label_name, label in legacy_labels.items():
        target = existing.get(label_name)
        if target and (target.type != label.type or [a.model_dump() for a in target.attributes] != [a.model_dump() for a in label.attributes]):
            raise CVATError(f"Project {project.project_id}: label {label_name!r} is incompatible with the existing task")
    missing = sorted((set(labels) | set(legacy_labels)) - set(existing))
    if missing:
        client.request("PATCH", f"projects/{project.project_id}", {"labels": [
            legacy_labels[label].model_dump(mode="json", exclude={"id", "sublabels"})
            if label in legacy_labels else label_payload(label, fields)
            for label in missing
        ]})
    for task_id, project_id in sorted(task_projects([row.task_id for row in rows]).items()):
        if project_id is None:
            client.move_task(task_id, project.project_id)
        elif project_id != project.project_id:
            raise CVATError(f"Dataset {dataset_id}: task {task_id} belongs to project {project_id}, expected {project.project_id}")
    return project
