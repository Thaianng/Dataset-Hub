"""Unit test cho storage_api/labelstudio_sync.py::sync_project.

Fake DB/S3 thay vì mock từng call: hàm này chủ yếu là DÂY NỐI (export -> lọc ->
land -> commit), nên thứ đáng kiểm là nó nối đúng — `original_name` ổn định
qua các lần chốt, ảnh đã gỡ khỏi bộ bị loại, và "chưa ai gán nhãn" trả về kết
quả bình thường chứ không phải exception.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest

from storage_api.labelstudio_sync import (
    LabelStudioCheckpointError,
    SyncOutcome,
    checkpoint_dataset_projects,
    project_original_name,
    sync_project,
)

DATASET_ID = UUID("00000000-0000-4000-8000-000000000001")
HASH_A = "a" * 64
HASH_B = "b" * 64


def _export_zip(images: list[dict], annotations: list[dict]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "result.json",
            json.dumps({"images": images, "annotations": annotations, "categories": []}),
        )
    return buffer.getvalue()


@dataclass
class _FakeCommitted:
    annotation_set_id: UUID
    assets: list[str]


class _FakeDatabase:
    """Chỉ những method mà sync_project thật sự gọi."""

    def __init__(self, assigned: list[str], active: list[str]) -> None:
        self._assigned = [bytes.fromhex(value) for value in assigned]
        self._active = {bytes.fromhex(value) for value in active}
        self.dimensions_asked_for: list[bytes] = []

    def labelstudio_project_asset_hashes(self, project_id: int) -> list[bytes]:
        return list(self._assigned)

    def active_dataset_image_hashes(self, dataset_id: UUID, hashes: list[bytes]) -> set[bytes]:
        return {value for value in hashes if value in self._active}

    def image_dimensions(self, hashes: list[bytes]) -> dict[str, tuple[int, int]]:
        self.dimensions_asked_for = list(hashes)
        return {value.hex(): (640, 480) for value in hashes}


class _FakeS3:
    raw_root = "raw/"

    def __init__(self) -> None:
        self.landed: dict[str, bytes] = {}

    def put_landing(self, key: str, content: bytes, media_type: str) -> None:
        self.landed[key] = content


SETTINGS = SimpleNamespace(
    labelstudio_url="http://labelstudio:8080",
    labelstudio_refresh_token="refresh",
    max_annotation_bytes=1_000_000,
)


def _run(database: _FakeDatabase, s3: _FakeS3, zip_bytes: bytes, captured: list):
    def fake_commit(_s3, _db, request, _max_bytes, review_status):
        assert review_status == "accepted"
        captured.append(request)
        return SimpleNamespace(
            annotation_set=_FakeCommitted(uuid4(), list(request.assets)), replayed=False
        )

    with patch("storage_api.labelstudio_sync.export_coco", return_value=zip_bytes), patch(
        "storage_api.labelstudio_sync.commit_annotation", side_effect=fake_commit
    ):
        return sync_project(
            SETTINGS, database, s3, 42, DATASET_ID, "object-detection", "annt"
        )


def test_commits_annotated_images_of_the_shard() -> None:
    zip_bytes = _export_zip(
        [{"id": 0, "width": 640, "height": 480, "file_name": f"images/71b22cbd__{HASH_A}"}],
        [{"id": 0, "image_id": 0, "category_id": 0, "bbox": [1, 2, 3, 4]}],
    )
    captured: list = []
    outcome = _run(_FakeDatabase([HASH_A, HASH_B], [HASH_A, HASH_B]), _FakeS3(), zip_bytes, captured)

    assert outcome.skipped_reason is None
    assert outcome.asset_count == 1
    request = captured[0]
    assert request.assets == [HASH_A]
    assert request.annotation_format == "coco"
    assert request.source_system == "labelstudio"
    assert request.metadata == {"labelstudio_project_id": 42}


def test_original_name_is_stable_so_supersedes_chains() -> None:
    # commit_annotation() suy ra `supersedes` bằng cách tìm annotation set
    # active CÙNG original_name (annotation.py). Đổi tên giữa hai lần chốt là
    # đứt chuỗi version của phần này và lần sau thành "v1" của chuỗi mới.
    zip_bytes = _export_zip(
        [{"id": 0, "width": 1, "height": 1, "file_name": f"images/71b22cbd__{HASH_A}"}], []
    )
    captured: list = []
    for _ in range(2):
        _run(_FakeDatabase([HASH_A], [HASH_A]), _FakeS3(), zip_bytes, captured)
    assert captured[0].original_name == captured[1].original_name == project_original_name(42)
    # ...nhưng landing_key thì phải KHÁC nhau: annotation_sets có UNIQUE
    # (dataset_id, landing_key), trùng key là lần chốt thứ hai vỡ.
    assert captured[0].landing_key != captured[1].landing_key


def test_skips_when_nothing_is_annotated_yet() -> None:
    # Kết quả bình thường, không phải lỗi: bấm "Đồng bộ" trên một phần chưa ai
    # đụng tới, hoặc worker chạy do một event về ảnh đã bị gỡ.
    captured: list = []
    outcome = _run(_FakeDatabase([HASH_A], [HASH_A]), _FakeS3(), _export_zip([], []), captured)
    assert outcome.annotation_set_id is None
    assert outcome.skipped_reason is not None
    assert captured == []


def test_drops_images_no_longer_in_the_dataset() -> None:
    # HASH_B đã bị gỡ khỏi bộ nhưng vẫn còn task bên Label Studio. Không loại
    # thì commit_annotation() từ chối cả file (validate_asset_references).
    zip_bytes = _export_zip(
        [
            {"id": 0, "width": 1, "height": 1, "file_name": f"images/71b22cbd__{HASH_A}"},
            {"id": 1, "width": 1, "height": 1, "file_name": f"images/c978f6f2__{HASH_B}"},
        ],
        [{"id": 0, "image_id": 1, "category_id": 0, "bbox": [1, 2, 3, 4]}],
    )
    captured: list = []
    s3 = _FakeS3()
    outcome = _run(_FakeDatabase([HASH_A, HASH_B], [HASH_A]), s3, zip_bytes, captured)

    assert outcome.skipped_reason is None
    assert captured[0].assets == [HASH_A]
    landed = json.loads(next(iter(s3.landed.values())))
    assert [entry["file_name"] for entry in landed["images"]] == [HASH_A]
    assert landed["annotations"] == []


def test_fills_dimensions_only_for_images_still_in_the_dataset() -> None:
    zip_bytes = _export_zip(
        [{"id": 0, "width": None, "height": None, "file_name": f"images/71b22cbd__{HASH_A}"}], []
    )
    database = _FakeDatabase([HASH_A, HASH_B], [HASH_A])
    s3 = _FakeS3()
    _run(database, s3, zip_bytes, [])
    assert database.dimensions_asked_for == [bytes.fromhex(HASH_A)]
    landed = json.loads(next(iter(s3.landed.values())))
    assert (landed["images"][0]["width"], landed["images"][0]["height"]) == (640, 480)


class _CheckpointDatabase:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.finished: list[tuple] = []
        self.errors: list[tuple[int, str | None]] = []

    def list_labelstudio_projects(self, dataset_id: UUID, task: str | None) -> list[dict]:
        return list(self.rows)

    def finish_labelstudio_sync(
        self,
        project_id: int,
        requested_at: datetime,
        moment: datetime,
        annotation_set_id: UUID | None,
        error: str | None,
    ) -> None:
        self.finished.append(
            (project_id, requested_at, moment, annotation_set_id, error)
        )

    def set_labelstudio_project_error(self, project_id: int, error: str | None) -> None:
        self.errors.append((project_id, error))


def _checkpoint_row(project_id: int, requested_at: datetime | None) -> dict:
    return {
        "project_id": project_id,
        "task": "object-detection",
        "webhook_id": project_id + 100,
        "sync_requested_at": requested_at,
    }


def test_checkpoint_commits_only_dirty_projects() -> None:
    requested_at = datetime(2026, 8, 30, tzinfo=UTC)
    database = _CheckpointDatabase(
        [_checkpoint_row(10, None), _checkpoint_row(11, requested_at)]
    )
    s3 = _FakeS3()
    annotation_set_id = uuid4()
    with patch(
        "storage_api.labelstudio_sync.sync_project",
        return_value=SyncOutcome(annotation_set_id, False, 3),
    ) as sync:
        outcome = checkpoint_dataset_projects(
            SETTINGS, database, s3, DATASET_ID, "release-owner"
        )

    assert outcome.synced_project_count == 1
    assert outcome.annotation_set_ids == (annotation_set_id,)
    sync.assert_called_once_with(
        SETTINGS,
        database,
        s3,
        11,
        DATASET_ID,
        "object-detection",
        "release-owner",
    )
    assert database.finished[0][0] == 11
    assert database.finished[0][1] == requested_at
    assert database.finished[0][3] == annotation_set_id


def test_checkpoint_rejects_projects_without_webhooks() -> None:
    row = _checkpoint_row(12, None)
    row["webhook_id"] = None
    database = _CheckpointDatabase([row])

    with pytest.raises(LabelStudioCheckpointError, match=r"project_ids=\[12\]"):
        checkpoint_dataset_projects(SETTINGS, database, _FakeS3(), DATASET_ID, "owner")


def test_checkpoint_records_project_error_and_aborts_release() -> None:
    database = _CheckpointDatabase(
        [_checkpoint_row(13, datetime(2026, 8, 30, tzinfo=UTC))]
    )
    with patch(
        "storage_api.labelstudio_sync.sync_project",
        side_effect=RuntimeError("export unavailable"),
    ), pytest.raises(LabelStudioCheckpointError, match="project_id=13"):
        checkpoint_dataset_projects(
            SETTINGS, database, _FakeS3(), DATASET_ID, "owner"
        )

    assert database.finished == []
    assert database.errors[0][0] == 13
    assert "export unavailable" in str(database.errors[0][1])
