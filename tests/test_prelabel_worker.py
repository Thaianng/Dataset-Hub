import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from storage_api.prelabel_batches import _fit_coco
from storage_api.prelabel_worker import _finalize_run, _tick

RUN_ID = UUID("00000000-0000-4000-8000-000000000010")
DATASET_ID = UUID("00000000-0000-4000-8000-000000000001")
ANNOTATION_SET_ID = UUID("00000000-0000-4000-8000-000000000020")


class _Database:
    def __init__(self) -> None:
        self.finished: tuple | None = None
        self.annotation_set_id: UUID | None = None

    def mark_prelabel_run_merging(self, run_id: UUID) -> bool:
        return True

    def prelabel_run(self, run_id: UUID) -> dict:
        return {
            "dataset_id": DATASET_ID,
            "status": "merging",
            "created_by": "owner",
            "n_total": 1,
            "n_done": 1,
            "dataset_version": None,
            "n_failed": 0,
            "annotation_set_id": self.annotation_set_id,
            "error_msg": None,
            "endpoint_config": {
                "preset": None, "url": "https://model.example", "model": "layout", "task": "object-detection",
                "prompt": "Read layout", "max_tokens": 1024, "temperature": 0,
            },
        }

    def save_prelabel_annotation_batches(self, run_id: UUID, batch_ids: list[UUID]) -> None:
        self.annotation_set_id = batch_ids[0]

    def done_prelabel_items(self, run_id: UUID) -> list[dict]:
        return [
            {
                "content_sha256": "a" * 64,
                "original_name": "image.jpg",
                "width": 640,
                "height": 480,
                "result_landing_key": "raw/prelabel-result.json",
            }
        ]

    def finish_prelabel_run(
        self,
        run_id: UUID,
        status: str,
        annotation_set_id: UUID | None,
        dataset_version: str | None,
        error_msg: str | None,
    ) -> None:
        self.finished = (
            run_id,
            status,
            annotation_set_id,
            dataset_version,
            error_msg,
        )


class _S3:
    raw_root = "raw/"
    bucket = "bucket"

    def read_object(
        self, bucket: str, key: str, max_bytes: int, setting_name: str
    ) -> bytes:
        return b'{"text":"[]","elapsed_ms":10,"regions":[{"label":"paragraph","bbox_2d":[0,0,500,500],"text":"Hello"}]}'

    def put_landing(self, key: str, content: bytes, media_type: str) -> None:
        return None


def test_prelabel_commits_and_automatically_freezes_dataset_version() -> None:
    database = _Database()
    with patch("storage_api.prelabel_worker.commit_prelabel_batches", return_value=[ANNOTATION_SET_ID]), patch(
        "storage_api.prelabel_worker.release_prelabel_version",
        return_value=SimpleNamespace(dataset_version=f"prelabel-{RUN_ID}"),
    ) as release:
        _finalize_run(
            database,
            _S3(),
            SimpleNamespace(max_annotation_bytes=1024),
            RUN_ID,
            SimpleNamespace(),
        )

    assert database.finished == (RUN_ID, "done", ANNOTATION_SET_ID, f"prelabel-{RUN_ID}", None)
    assert release.call_args.args[1:3] == (RUN_ID, f"prelabel-{RUN_ID}")


def test_prelabel_resumes_version_publication_without_recommitting_labels() -> None:
    database = _Database()
    database.annotation_set_id = ANNOTATION_SET_ID
    with patch("storage_api.prelabel_worker.commit_prelabel_batches") as commit, patch(
        "storage_api.prelabel_worker.release_prelabel_version",
        return_value=SimpleNamespace(dataset_version=f"prelabel-{RUN_ID}"),
    ):
        _finalize_run(database, _S3(), SimpleNamespace(), RUN_ID, SimpleNamespace())
    commit.assert_not_called()
    assert database.finished == (RUN_ID, "done", ANNOTATION_SET_ID, f"prelabel-{RUN_ID}", None)


def test_legacy_unfinished_run_fails_without_calling_removed_provider() -> None:
    database = _Database()
    run = {"run_id": RUN_ID, "annotation_set_id": ANNOTATION_SET_ID, "dataset_version": None, "endpoint_config": None}
    with patch("storage_api.prelabel_worker.claim_preview", return_value=None):
        _tick(SimpleNamespace(_pool=None, claim_next_running_prelabel_run=lambda: run,
            finish_prelabel_run=database.finish_prelabel_run), _S3(), SimpleNamespace(), SimpleNamespace())
    assert database.finished[:4] == (RUN_ID, "failed", ANNOTATION_SET_ID, None)
    assert "start a new run" in database.finished[4]



def test_coco_batch_splits_when_serialized_bytes_exceed_limit() -> None:
    images = [
        {"content_sha256": format(index, "064x"), "width": 640, "height": 480,
         "regions": [{"label": "paragraph", "bbox_2d": [0, 0, 500, 500], "text": "x" * 600}]}
        for index in range(2)
    ]
    batches = list(_fit_coco(images, 1200))
    assert len(batches) == 2
    assert [asset for assets, _ in batches for asset in assets] == [image["content_sha256"] for image in images]
    for assets, content in batches:
        assert len(content) <= 1200
        assert json.loads(content)["images"][0]["file_name"] == assets[0]
