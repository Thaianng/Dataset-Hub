"""Commit Label Studio drafts at the dataset-version checkpoint.

Mỗi project là MỘT chuỗi version riêng: `original_name` cố định theo
project_id, nên `commit_annotation()` tự suy ra `supersedes` trỏ về lần chốt
trước CỦA CHÍNH PHẦN ĐÓ (xem storage_api/annotation.py). Một bộ dữ liệu bị
cắt thành 5 phần thì có 5 chuỗi version chạy song song, không giẫm lên nhau —
đúng ý "mỗi project update đánh một version nhỏ". Các phần không tranh chấp vì
tập ảnh của chúng rời nhau (bảng labelstudio_project_assets đảm bảo điều đó).
"""

from __future__ import annotations

import io
import logging
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from storage_api.annotation import commit_annotation
from storage_api.database import DatabaseConnector
from storage_api.labelstudio_bridge import rewrite_coco_file_names
from storage_api.labelstudio_client import LabelStudioConfig, export_coco
from storage_api.models import AnnotationCommitRequest
from storage_api.s3 import S3Connector, landing_key
from storage_api.settings import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncOutcome:
    annotation_set_id: UUID | None
    replayed: bool
    asset_count: int
    # Không None nghĩa là KHÔNG có version mới nào được chốt, kèm lý do — đây
    # là kết quả bình thường (chưa ai gán nhãn phần này), không phải lỗi.
    skipped_reason: str | None = None


@dataclass(frozen=True)
class CheckpointOutcome:
    synced_project_count: int
    annotation_set_ids: tuple[UUID, ...]


class LabelStudioCheckpointError(RuntimeError):
    """A dataset release cannot include a reliable Label Studio checkpoint."""


def labelstudio_config(settings: Settings) -> LabelStudioConfig:
    return LabelStudioConfig(
        base_url=settings.labelstudio_url.rstrip("/"),
        refresh_token=settings.labelstudio_refresh_token,
    )


def project_original_name(project_id: int) -> str:
    """Danh tính của chuỗi version. KHÔNG được đổi giữa các lần sync: đổi là
    `active_sibling_annotation_set()` không tìm thấy bản trước nữa, chuỗi
    supersedes đứt và lần chốt kế tiếp thành "v1" của một chuỗi mới."""
    return f"labelstudio-project-{project_id}.json"


def sync_project(
    settings: Settings,
    database: DatabaseConnector,
    s3: S3Connector,
    project_id: int,
    dataset_id: UUID,
    task: str,
    created_by: str,
) -> SyncOutcome:
    """Export COCO -> chuẩn hoá -> commit thành annotation set mới.

    Raise nguyên các exception domain (LabelStudioClientError,
    AnnotationValidationError, ConflictError, NotFoundError,
    ObjectTooLargeError, CocoRewriteError) — tầng gọi tự quyết định thành HTTP
    status hay dòng log.
    """
    zip_bytes = export_coco(labelstudio_config(settings), project_id)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        coco_bytes = archive.read("result.json")

    # Chỉ giữ ảnh CÒN là thành viên sống của bộ. Ảnh bị gỡ khỏi dataset sau khi
    # đã đẩy sang Label Studio vẫn nằm nguyên trong export bên đó, mà
    # commit_annotation() từ chối nhãn trỏ tới ảnh không còn là thành viên —
    # không lọc ở đây thì một ảnh bị gỡ làm hỏng mọi lượt sync sau của cả phần.
    assigned = database.labelstudio_project_asset_hashes(project_id)
    active = database.active_dataset_image_hashes(dataset_id, assigned)
    keep_only = {value.hex() for value in active}
    dimensions = database.image_dimensions(list(active))

    rewritten_bytes, content_hashes = rewrite_coco_file_names(
        coco_bytes, dimensions=dimensions, keep_only=keep_only
    )
    if not content_hashes:
        return SyncOutcome(
            annotation_set_id=None,
            replayed=False,
            asset_count=0,
            skipped_reason="chưa có task nào được gán nhãn trong phần này",
        )

    moment = datetime.now(UTC)
    original_name = project_original_name(project_id)
    key = landing_key(s3.raw_root, "labelstudio", original_name, moment, uuid4().hex)
    s3.put_landing(key, rewritten_bytes, "application/json")

    commit_request = AnnotationCommitRequest(
        annotation_set_id=uuid4(),
        dataset_id=dataset_id,
        task=task,
        annotation_format="coco",
        media_type="application/json",
        source_system="labelstudio",
        original_name=original_name,
        landing_key=key,
        created_by=created_by,
        assets=content_hashes,
        metadata={"labelstudio_project_id": project_id},
    )
    result = commit_annotation(
        s3, database, commit_request, settings.max_annotation_bytes, "accepted"
    )
    return SyncOutcome(
        annotation_set_id=result.annotation_set.annotation_set_id,
        replayed=result.replayed,
        asset_count=len(result.annotation_set.assets),
    )


def checkpoint_dataset_projects(
    settings: Settings,
    database: DatabaseConnector,
    s3: S3Connector,
    dataset_id: UUID,
    created_by: str,
) -> CheckpointOutcome:
    """Commit every dirty shard once before freezing a dataset release.

    The webhook only updates ``sync_requested_at``. This function is the sole
    policy boundary that turns those drafts into immutable annotation sets.
    A webhook arriving while a shard is exported remains dirty because
    ``finish_labelstudio_sync`` clears only the timestamp it observed.
    """
    rows = database.list_labelstudio_projects(dataset_id, None)
    missing_webhooks = [int(row["project_id"]) for row in rows if row["webhook_id"] is None]
    if missing_webhooks:
        raise LabelStudioCheckpointError(
            "Label Studio projects are missing change webhooks; open the Labeling tab "
            "and run 'Open / update' before creating a dataset version: "
            f"dataset_id={dataset_id}, project_ids={missing_webhooks!r}"
        )

    annotation_set_ids: list[UUID] = []
    synced_project_count = 0
    for row in rows:
        requested_at = row["sync_requested_at"]
        if requested_at is None:
            continue
        project_id = int(row["project_id"])
        try:
            outcome = sync_project(
                settings,
                database,
                s3,
                project_id,
                dataset_id,
                str(row["task"]),
                created_by,
            )
        except Exception as error:
            detail = (
                "Label Studio checkpoint failed; the dataset version was not created: "
                f"dataset_id={dataset_id}, project_id={project_id}, error={error}"
            )
            database.set_labelstudio_project_error(project_id, detail[:500])
            raise LabelStudioCheckpointError(detail) from error

        database.finish_labelstudio_sync(
            project_id,
            requested_at,
            datetime.now(UTC),
            outcome.annotation_set_id,
            None,
        )
        synced_project_count += 1
        if outcome.annotation_set_id is not None:
            annotation_set_ids.append(outcome.annotation_set_id)

    return CheckpointOutcome(
        synced_project_count=synced_project_count,
        annotation_set_ids=tuple(annotation_set_ids),
    )
