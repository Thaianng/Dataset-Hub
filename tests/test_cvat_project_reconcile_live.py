"""Grouping a dataset's tasks into its CVAT project reads CVAT's tables once, not one request per task.

Production case: job creation for a partner engagement reconciled the project before every new task and
fetched all ~800 existing tasks over HTTP, three times. Each 10-image task waited about two minutes.
"""

import os
from types import SimpleNamespace
from uuid import uuid4

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.utils import timezone

from storage_api.cvat_client import CVATConnector, configured_cvat
from storage_api.cvat_projects import ensure_project
from storage_api.db.cvat import CVATProjectRow, CVATTaskRow


class Database:
    """The Hub tables ensure_project touches, in memory."""

    def __init__(self, dataset_id, task_ids: list[int]) -> None:
        self.dataset_id = dataset_id
        self.rows = {task_id: CVATTaskRow(task_id=task_id, project_id=None, dataset_id=dataset_id, task="object-detection",
            label_tasks=["object-detection"], title=f"t{task_id}", created_by="test", created_at=timezone.now(),
            request_id=None, ready=True, last_annotation_set_id=None, sync_revision=None, sync_error=None, synced_at=None)
            for task_id in task_ids}
        self.project: CVATProjectRow | None = None
        self.audit: list[tuple[str, dict]] = []

    def cvat_assignment_deletion(self, dataset_id):
        return None

    def cvat_tasks(self, dataset_id):
        return list(self.rows.values())

    def record_audit(self, actor, action, dataset_id, detail):
        self.audit.append((action, detail))

    def delete_cvat_task_mapping(self, task_id):
        del self.rows[task_id]

    def cvat_project(self, dataset_id):
        return self.project

    def create_cvat_project(self, dataset_id, project_id):
        self.project = CVATProjectRow(dataset_id=dataset_id, project_id=project_id)
        return self.project

    def delete_cvat_project_mapping(self, dataset_id):
        self.project = None


def test_project_reconcile_reads_cvat_tables_once(monkeypatch) -> None:
    client = configured_cvat()
    name = f"reconcile-{uuid4().hex[:8]}"
    legacy = [client.request("POST", "tasks", {"name": f"{name}-legacy-{index}", "labels": [{"name": "Legacy"}]}).json()["id"]
              for index in range(3)]
    gone = client.request("POST", "tasks", {"name": f"{name}-gone", "labels": [{"name": "Legacy"}]}).json()["id"]
    client.delete_task(gone)
    database = Database(uuid4(), [*legacy, gone])
    storage = SimpleNamespace(database=database)
    calls: list[int] = []
    original = CVATConnector.task
    monkeypatch.setattr(CVATConnector, "task", lambda self, task_id: calls.append(task_id) or original(self, task_id))
    project = None
    try:
        project = ensure_project(storage, database.dataset_id, name, ["Paragraph"])
        # The externally deleted task is unlinked and recorded; the others join the project with their labels.
        assert sorted(database.rows) == sorted(legacy)
        assert [(action, detail["task_id"]) for action, detail in database.audit] == [("cvat.task_deleted_externally", gone)]
        assert {client.task(task_id).project_id for task_id in legacy} == {project.project_id}
        assert {label.name for label in client.project_labels(project.project_id)} == {"Legacy", "Paragraph"}
        calls.clear()
        # Reconciling again (as every provisioning poll does) changes nothing and fetches no task over HTTP.
        assert ensure_project(storage, database.dataset_id, name, ["Paragraph"]) == project
        assert calls == []
        assert sorted(database.rows) == sorted(legacy)
    finally:
        if project is not None:
            client.delete_project(project.project_id)
        for task_id in legacy:
            try:
                client.delete_task(task_id)
            except Exception:
                pass
