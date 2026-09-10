from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

from storage_api.db.cvat import CVATTaskRow
from storage_api.cvat_client import CVATError
from storage_api.routers import datasets


class FakeDatabase:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    def cvat_tasks(self, dataset_id: UUID) -> list[CVATTaskRow]:
        return []

    def cvat_project(self, dataset_id: UUID) -> None:
        return None

    def try_acquire_dataset_version_lock(self, dataset_id: UUID) -> object:
        return object()

    def release_dataset_version_lock(self, lock: object, dataset_id: UUID) -> None:
        pass

    def list_labelstudio_projects(
        self, dataset_id: UUID, task: str | None
    ) -> list[dict[str, int]]:
        return [{"project_id": 11}, {"project_id": 12}]

    def record_audit(
        self,
        user_id: UUID | None,
        action: str,
        dataset_id: UUID,
        metadata: dict[str, object],
    ) -> None:
        self.events.append("audit")

    def delete_dataset(self, dataset_id: UUID) -> list[bytes]:
        self.events.append("database")
        return []


class FakeIceberg:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    def delete_dataset_state(self, dataset_id: str) -> None:
        self.events.append("iceberg")


def storage(events: list[str]) -> SimpleNamespace:
    return SimpleNamespace(
        database=FakeDatabase(events),
        settings=SimpleNamespace(),
        iceberg=FakeIceberg(events),
        s3=SimpleNamespace(),
    )


def test_hard_delete_removes_cvat_tasks_before_registry() -> None:
    events: list[str] = []

    def fake_delete_project(context: object, dataset_id: UUID) -> None:
        events.append("cvat")

    with patch.object(
        datasets, "delete_cvat_tasks", side_effect=fake_delete_project
    ), patch.object(datasets, "collect_orphan_blobs_among", return_value={}):
        datasets._hard_delete_and_gc(
            storage(events), uuid4(), uuid4(), "dataset.deleted", {"slug": "x"}
        )

    assert events == ["cvat", "audit", "database", "iceberg"]


def test_cvat_failure_keeps_dataset_and_skips_delete_audit() -> None:
    events: list[str] = []

    def fake_delete_project(context: object, dataset_id: UUID) -> None:
        events.append("cvat")
        raise CVATError("unavailable")

    with patch.object(datasets, "delete_cvat_tasks", side_effect=fake_delete_project):
        with pytest.raises(HTTPException) as raised:
            datasets._hard_delete_and_gc(
                storage(events), uuid4(), uuid4(), "dataset.deleted", {"slug": "x"}
            )

    assert raised.value.status_code == 502
    assert events == ["cvat"]

