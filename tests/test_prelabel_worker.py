from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from storage_api.prelabel_worker import _finalize_run

RUN_ID = UUID("00000000-0000-4000-8000-000000000010")
DATASET_ID = UUID("00000000-0000-4000-8000-000000000001")
ANNOTATION_SET_ID = UUID("00000000-0000-4000-8000-000000000020")


class _Database:
    def __init__(self) -> None:
        self.finished: tuple | None = None

    def mark_prelabel_run_merging(self, run_id: UUID) -> bool:
        return True

    def prelabel_run(self, run_id: UUID) -> dict:
        return {
            "dataset_id": DATASET_ID,
            "created_by": "owner",
            "n_total": 1,
            "n_failed": 0,
        }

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
        return b"{}"

    def put_landing(self, key: str, content: bytes, media_type: str) -> None:
        return None


def test_prelabel_commits_live_annotation_without_freezing_dataset_version() -> None:
    database = _Database()
    result = SimpleNamespace(
        annotation_set=SimpleNamespace(annotation_set_id=ANNOTATION_SET_ID)
    )
    with patch(
        "storage_api.prelabel_worker.prelabel_coco.boxes_from_idp_result",
        return_value=[],
    ), patch(
        "storage_api.prelabel_worker.prelabel_coco.build_coco",
        return_value={"images": [], "annotations": [], "categories": []},
    ), patch("storage_api.prelabel_worker.commit_annotation", return_value=result):
        _finalize_run(
            database,
            _S3(),
            SimpleNamespace(max_annotation_bytes=1024),
            SimpleNamespace(),
            RUN_ID,
        )

    assert database.finished == (RUN_ID, "done", ANNOTATION_SET_ID, None, None)
