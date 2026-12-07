"""Job creation keeps going on production: it is not starved by the CVAT synchronizer, and one CVAT worker crash
does not stop a run of hundreds of tasks.

Production cases:
- a 1-job request waited 2 min 20 s while the synchronizer worked through a backlog of saved tasks, releasing and
  re-taking the dataset lock between tasks faster than the provision worker's 2 s try-lock poll;
- a 500-job run stopped at task 2023 because CVAT's import work-horse segfaulted (signal 11) on valid images.
"""

import os
from types import SimpleNamespace
from uuid import uuid4

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.utils import timezone

from storage_api import cvat_sync_worker
from storage_api.cvat_client import CVATError
from storage_api.db.cvat import CVATTaskRow
from storage_api.routers import cvat as cvat_router

CRASH = "CVAT request action=create&target=task&target_id=7 failed: Work-horse terminated unexpectedly; waitpid returned 139 (signal 11); "


def task_row(task_id: int, request_id: str | None = None) -> CVATTaskRow:
    return CVATTaskRow(task_id=task_id, project_id=None, dataset_id=uuid4(), task="object-detection",
        label_tasks=["object-detection"], title=f"t{task_id}", created_by="test", created_at=timezone.now(),
        request_id=request_id, ready=True, last_annotation_set_id=None, sync_revision=None, sync_error=None, synced_at=None)


def test_synchronizer_yields_to_a_run_queued_between_tasks(monkeypatch) -> None:
    rows = [task_row(task_id) for task_id in (1, 2, 3)]
    queued = {"run": False}
    synced: list[int] = []

    def sync_task(storage, row, actor):
        synced.append(row.task_id)
        # A reviewer asks for jobs while the first task synchronizes.
        queued["run"] = True

    database = SimpleNamespace(cvat_assignment_deletion=lambda dataset: None, cvat_tasks=lambda dataset: rows,
        try_acquire_dataset_version_lock=lambda dataset: object(), release_dataset_version_lock=lambda lock, dataset: None,
        working_state=lambda dataset: SimpleNamespace(reverting_to=None))
    monkeypatch.setattr(cvat_sync_worker, "provisioning", lambda storage, dataset: queued["run"])
    monkeypatch.setattr(cvat_sync_worker, "changed_tasks", lambda storage, dataset: {1, 2, 3})
    monkeypatch.setattr(cvat_sync_worker, "sync_task", sync_task)
    cvat_sync_worker.synchronize_dataset(SimpleNamespace(database=database), uuid4())
    assert synced == [1]


class Client:
    """CVAT whose import worker crashes on the first `crashes` uploads."""

    def __init__(self, crashes: int, message: str = CRASH) -> None:
        self.crashes, self.message = crashes, message
        self.attached: list[list[str]] = []
        self.failed: set[str] = set()

    def request_status(self, request_id):
        return SimpleNamespace(status="failed", message=self.message) if request_id in self.failed else SimpleNamespace(status="finished")

    def task(self, task_id):
        return SimpleNamespace(data=None)

    def cloud_binding(self):
        return SimpleNamespace(id=1, bucket="bucket", prefix="raw/")

    def attach_cloud_images(self, task_id, binding_id, keys):
        self.attached.append(keys)
        return f"request-{len(self.attached)}"

    def wait_for_request(self, request_id):
        if len(self.attached) <= self.crashes:
            self.failed.add(request_id)
            raise CVATError(self.message)


def upload(monkeypatch, client: Client) -> list[str | None]:
    requests: list[str | None] = []
    database = SimpleNamespace(blob=lambda digest: SimpleNamespace(s3_bucket="bucket", s3_key=f"raw/{digest.hex()}"),
        set_cvat_request=lambda task_id, request_id: requests.append(request_id),
        clear_cvat_request=lambda task_id: requests.append(None))
    monkeypatch.setattr(cvat_router, "discard_failed_upload", lambda task_id: True)
    cvat_router.upload_task_images(SimpleNamespace(database=database), client, task_row(7), [b"\x01", b"\x02"])
    return requests


def test_worker_crash_attaches_the_images_again(monkeypatch) -> None:
    client = Client(crashes=2)
    # Each crashed upload is discarded and its request cleared before the images are attached again.
    assert upload(monkeypatch, client) == ["request-1", None, "request-2", None, "request-3"]
    assert client.attached == [["raw/01", "raw/02"]] * 3


def test_repeated_worker_crashes_stop_the_run(monkeypatch) -> None:
    client = Client(crashes=cvat_router.UPLOAD_ATTEMPTS)
    with pytest.raises(CVATError, match="Work-horse terminated"):
        upload(monkeypatch, client)
    assert len(client.attached) == cvat_router.UPLOAD_ATTEMPTS


def test_other_upload_failures_are_not_retried(monkeypatch) -> None:
    client = Client(crashes=1, message="CVAT request r failed: Not found: raw/02")
    with pytest.raises(CVATError, match="Not found"):
        upload(monkeypatch, client)
    assert len(client.attached) == 1
