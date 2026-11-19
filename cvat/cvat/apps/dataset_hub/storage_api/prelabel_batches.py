"""Build bounded COCO artifacts from the durable per-image inference results."""

import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from itertools import batched
from typing import TypedDict
from uuid import UUID, uuid5

from pydantic import JsonValue

from storage_api.annotation import commit_annotation
from storage_api.annotation_normalize import json_bytes
from storage_api.database import DatabaseConnector
from storage_api.errors import ObjectTooLargeError
from storage_api.infer_worker import build_coco
from storage_api.ivp import InferResult
from storage_api.models import AnnotationCommitRequest
from storage_api.s3 import S3Connector, landing_key

logger = logging.getLogger(__name__)

BATCH_ASSETS = 1000
BATCH_BYTES = 16 * 1024 * 1024
READ_CONCURRENCY = 8


class CompletedImage(TypedDict):
    content_sha256: str
    result_landing_key: str
    width: int
    height: int


class PublicationRun(TypedDict):
    dataset_id: UUID
    created_by: str
    created_at: datetime
    endpoint_config: dict[str, JsonValue]
    retry_of_run_id: UUID | None


def _fit_coco(
    items: list[dict[str, JsonValue]], limit: int,
) -> Iterator[tuple[list[str], bytes]]:
    content = json_bytes(build_coco(items))
    if len(content) <= limit:
        yield [str(item["content_sha256"]) for item in items], content
        return
    if len(items) == 1:
        raise ObjectTooLargeError(
            f"Prelabel COCO for a single image exceeds the annotation byte limit: "
            f"content_sha256={items[0]['content_sha256']}, size_bytes={len(content)}, limit={limit}"
        )
    middle = len(items) // 2
    del content
    yield from _fit_coco(items[:middle], limit)
    yield from _fit_coco(items[middle:], limit)


def _coco_batches(
    s3: S3Connector, rows: list[CompletedImage], max_bytes: int,
) -> Iterator[tuple[list[str], bytes]]:
    limit = min(max_bytes, BATCH_BYTES)

    def read(row: CompletedImage) -> tuple[dict[str, JsonValue], int]:
        content = s3.read_object(s3.bucket, row["result_landing_key"], max_bytes, "MAX_ANNOTATION_BYTES")
        result = InferResult.model_validate_json(content)
        return {
            "content_sha256": row["content_sha256"], "width": row["width"], "height": row["height"],
            "regions": [region.model_dump(mode="json") for region in result.regions],
        }, len(content)

    images: list[dict[str, JsonValue]] = []
    input_bytes = 0
    with ThreadPoolExecutor(max_workers=READ_CONCURRENCY) as executor:
        for group in batched(rows, READ_CONCURRENCY):
            for image, size in executor.map(read, group):
                if images and (len(images) == BATCH_ASSETS or input_bytes + size > limit):
                    yield from _fit_coco(images, limit)
                    images = []
                    input_bytes = 0
                images.append(image)
                input_bytes += size
    if images:
        yield from _fit_coco(images, limit)


def commit_prelabel_batches(
    database: DatabaseConnector,
    s3: S3Connector,
    run_id: UUID,
    run: PublicationRun,
    rows: list[CompletedImage],
    task: str,
    max_bytes: int,
) -> list[UUID]:
    batch_ids: list[UUID] = []
    completed = 0
    for index, (assets, content) in enumerate(_coco_batches(s3, rows, max_bytes), start=1):
        source_id = uuid5(run_id, f"prelabel:{assets[0]}:{assets[-1]}:{len(assets)}")
        filename = f"prelabel-{run_id}-{index:05}.json"
        key = landing_key(s3.raw_root, "idp-prelabel", filename, run["created_at"], source_id.hex)
        if database.annotation_set_metadata(source_id) is None:
            s3.put_landing(key, content, "application/json")
        parent = run.get("retry_of_run_id")
        result = commit_annotation(s3, database, AnnotationCommitRequest(
            annotation_set_id=source_id,
            dataset_id=run["dataset_id"],
            task=task,
            annotation_format="coco",
            media_type="application/json",
            source_system="idp-prelabel",
            original_name=filename,
            landing_key=key,
            created_by=run["created_by"],
            assets=assets,
            metadata={"prelabel_run_id": str(run_id), "prelabel_staged": True, "endpoint": run["endpoint_config"],
                "retry_of_run_id": str(parent) if parent is not None else None},
        ), max_bytes, "accepted")
        batch_ids.append(result.annotation_set.annotation_set_id)
        completed += len(assets)
        logger.info("prelabel.batch_staged", extra={"run_id": str(run_id), "batch": index,
            "assets": completed, "total_assets": len(rows), "size_bytes": len(content)})
    return batch_ids
