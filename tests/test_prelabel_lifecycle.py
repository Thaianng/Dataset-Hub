from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from fastapi import HTTPException
from starlette.requests import Request

from storage_api.models import PrelabelReleaseRequest
from storage_api.routers.prelabel import (
    pause_prelabel_run,
    release_prelabel_run,
    resume_prelabel_run,
)


RUN_ID = UUID("00000000-0000-4000-8000-000000000010")
DATASET_ID = UUID("00000000-0000-4000-8000-000000000001")
ANNOTATION_SET_ID = UUID("00000000-0000-4000-8000-000000000020")


def _run(status: str, dataset_version: str | None) -> dict[str, object]:
    now = datetime.now(UTC)
    return {
        "run_id": RUN_ID,
        "dataset_id": DATASET_ID,
        "status": status,
        "n_total": 10,
        "n_done": 10,
        "n_failed": 0,
        "annotation_set_id": ANNOTATION_SET_ID if status == "done" else None,
        "dataset_version": dataset_version,
        "error_msg": None,
        "created_by": "owner",
        "created_at": now,
        "updated_at": now,
    }


class _LifecycleDatabase:
    def __init__(self, status: str) -> None:
        self.row = _run(status, None)
        self.audit_actions: list[str] = []

    def prelabel_run(self, run_id: UUID) -> dict[str, object] | None:
        return self.row if run_id == RUN_ID else None

    def pause_prelabel_run(self, run_id: UUID) -> bool:
        if run_id != RUN_ID or self.row["status"] not in {"pending", "running"}:
            return False
        self.row = {**self.row, "status": "paused"}
        return True

    def resume_prelabel_run(self, run_id: UUID) -> bool:
        if run_id != RUN_ID or self.row["status"] != "paused":
            return False
        self.row = {**self.row, "status": "running"}
        return True

    def record_audit(
        self,
        user_id: UUID | None,
        action: str,
        dataset_id: UUID,
        details: dict[str, str],
    ) -> None:
        self.audit_actions.append(action)


def _request(database: object) -> Request:
    app = SimpleNamespace(
        state=SimpleNamespace(
            storage=SimpleNamespace(database=database, s3=object(), iceberg=object())
        )
    )
    request = Request({"type": "http", "method": "POST", "path": "/", "headers": [], "app": app})
    request.state.current_user = SimpleNamespace(user_id=None, display_name="owner")
    return request


def test_pause_and_resume_preserve_one_run() -> None:
    database = _LifecycleDatabase("running")
    request = _request(database)

    with patch("storage_api.routers.prelabel.require_owner", return_value={}):
        paused = pause_prelabel_run(RUN_ID, request)
        resumed = resume_prelabel_run(RUN_ID, request)

    assert paused.status == "paused"
    assert resumed.status == "running"
    assert paused.run_id == resumed.run_id == RUN_ID
    assert database.audit_actions == ["prelabel.paused", "prelabel.resumed"]


def test_release_rejects_an_incomplete_run() -> None:
    database = _LifecycleDatabase("paused")
    request = _request(database)
    body = PrelabelReleaseRequest(dataset_version="prelabel-v1", created_by="owner")

    with patch("storage_api.routers.prelabel.require_owner", return_value={}):
        try:
            release_prelabel_run(RUN_ID, body, request)
        except HTTPException as error:
            assert error.status_code == 409
            assert "only be released after every item is resolved" in str(error.detail)
        else:
            raise AssertionError("an incomplete run must not be released")


class _ReleaseDatabase(_LifecycleDatabase):
    def __init__(self) -> None:
        super().__init__("done")
        self.linked_version: str | None = None
        self.lock = object()

    def annotation_set_metadata(self, annotation_set_id: UUID) -> SimpleNamespace | None:
        if annotation_set_id != ANNOTATION_SET_ID:
            return None
        return SimpleNamespace(
            dataset_id=DATASET_ID,
            source_system="idp-prelabel",
            metadata={"prelabel_run_id": str(RUN_ID)},
        )

    def try_acquire_dataset_version_lock(self, dataset_id: UUID) -> object | None:
        return self.lock if dataset_id == DATASET_ID else None

    def version_by_dataset(self, dataset_id: UUID, dataset_version: str) -> None:
        return None

    def dataset(self, dataset_id: UUID) -> dict[str, object] | None:
        return {"slug": "sample-dataset"} if dataset_id == DATASET_ID else None

    def link_prelabel_release(self, run_id: UUID, dataset_version: str) -> bool:
        if run_id != RUN_ID:
            return False
        self.linked_version = dataset_version
        self.row = {**self.row, "dataset_version": dataset_version}
        return True

    def release_dataset_version_lock(self, lock: object, dataset_id: UUID) -> None:
        assert lock is self.lock
        assert dataset_id == DATASET_ID


def test_release_freezes_the_exact_prelabel_annotation_set() -> None:
    database = _ReleaseDatabase()
    request = _request(database)
    body = PrelabelReleaseRequest(dataset_version="prelabel-v1", created_by="owner")
    frozen = object()

    with patch("storage_api.routers.prelabel.require_owner", return_value={}), patch(
        "storage_api.prelabel_version.freeze_version_from_annotation_sets",
        return_value=frozen,
    ) as freeze:
        result = release_prelabel_run(RUN_ID, body, request)

    assert result is frozen
    assert database.linked_version == "prelabel-v1"
    freeze.assert_called_once()
    assert freeze.call_args.args[4] == [ANNOTATION_SET_ID]
    assert freeze.call_args.args[5] == RUN_ID
    assert database.audit_actions == ["prelabel.released"]
