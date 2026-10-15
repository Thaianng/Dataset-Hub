"""Batch inference: INFER_CONCURRENCY slot threads call the endpoint per image and save reviewed images.

Each slot claims a single item at a time (highest priority first), so an image someone opens
starts at the next free slot instead of waiting for a whole batch. A slot holds an advisory lock,
so the concurrency is global even though every uvicorn process starts the same threads.

Predictions stay in infer_run_items until someone verifies them. Verified images (with their edits)
are saved into one accepted COCO set per run: new ones are merged into it, and when a saved image
stops being verified the set is rebuilt from the verified images and the old one is rejected.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import threading
import time
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from PIL import Image

from storage_api.annotation import commit_annotation
from storage_api.database import DatabaseConnector
from storage_api.db import infer_runs
from storage_api.inference_geometry import raw_frame_bbox
from storage_api.ivp import InferRequest, upright
from storage_api.models import AnnotationCommitRequest
from storage_api.openai_infer import Endpoint, InferError, configured_endpoints, infer_endpoint
from storage_api.s3 import S3Connector, landing_key
from storage_api.settings import Settings

logger = logging.getLogger(__name__)

IDLE_SECONDS = 2.0
ERROR_BACKOFF_SECONDS = 10.0
MAX_DATA_URL_IMAGE_BYTES = 10 * 1024 * 1024
# Annotation task each inference task is stored under; question answering has no boxes to save.
ANNOTATION_TASK = {"document-layout": "object-detection", "object-detection": "object-detection", "text-detection": "text-detection"}


def start_worker_threads(database: DatabaseConnector, s3: S3Connector, settings: Settings) -> list[threading.Thread]:
    slots = max(1, min(16, int(os.environ.get("INFER_CONCURRENCY", "2"))))
    threads = [threading.Thread(target=slot_loop, args=(database, s3, settings, slot), name=f"infer-worker-{slot}", daemon=True)
               for slot in range(slots)]
    for thread in threads:
        thread.start()
    return threads


def slot_loop(database: DatabaseConnector, s3: S3Connector, settings: Settings, slot: int) -> None:
    database.wait_for_schema()
    # Keep the connection referenced: if it were garbage-collected the slot lock would go with it.
    lock = infer_runs.try_acquire_slot(database._pool, slot)
    while lock is None:
        time.sleep(5)
        lock = infer_runs.try_acquire_slot(database._pool, slot)
    while True:
        try:
            if not tick(database, s3, settings):
                time.sleep(IDLE_SECONDS)
        except Exception:
            logger.exception("infer worker slot %s failed; retrying in %ss", slot, ERROR_BACKOFF_SECONDS)
            time.sleep(ERROR_BACKOFF_SECONDS)


def tick(database: DatabaseConnector, s3: S3Connector, settings: Settings) -> bool:
    pool = database._pool
    # Saving first: a review should reach the dataset in seconds even while a long run is busy.
    run = infer_runs.claim_sync(pool)
    if run is not None:
        sync_verified(database, s3, settings, run)
        return True
    item = infer_runs.claim_item(pool)
    if item is None:
        run = infer_runs.claim_resolved_run(pool)
        if run is None:
            return False
        finalize(database, s3, settings, run)
        return True
    try:
        process(database, s3, settings, item)
    except Exception as error:  # noqa: BLE001 - one bad image must not stop the run
        logger.warning("infer item failed: run_id=%s content_sha256=%s error=%s", item["run_id"], item["content_sha256"], error)
        infer_runs.mark_item_failed(pool, item["run_id"], item["content_sha256"], str(error))
    return True


def run_endpoint(run: dict[str, Any]) -> Endpoint:
    if not run["preset"]:
        return Endpoint(name="custom", url=run["endpoint_url"], model=run["model"])
    preset = next((item for item in configured_endpoints() if item.name == run["preset"]), None)
    if preset is None:
        raise InferError(f"Infer endpoint preset was removed from INFER_ENDPOINTS: {run['preset']}")
    return preset


def image_data_url(content: bytes) -> tuple[str, int]:
    """Upright PNG/JPEG/WebP under 10 MB go as they are; anything else is re-encoded as JPEG. Also returns the EXIF orientation."""
    content, _, orientation = upright(content)
    with Image.open(io.BytesIO(content)) as image:
        kind = image.format
        if kind not in {"PNG", "JPEG", "WEBP"} or len(content) > MAX_DATA_URL_IMAGE_BYTES:
            buffer = io.BytesIO()
            image.convert("RGB").save(buffer, format="JPEG", quality=90)
            content, kind = buffer.getvalue(), "JPEG"
    return f"data:image/{kind.lower()};base64,{base64.b64encode(content).decode('ascii')}", orientation


def process(database: DatabaseConnector, s3: S3Connector, settings: Settings, item: dict[str, Any]) -> None:
    pool = database._pool
    run = infer_runs.get_run_row(pool, item["run_id"])
    image = database.image(bytes.fromhex(item["content_sha256"]))
    if run is None or image is None:
        raise RuntimeError(f"run or image no longer exists: content_sha256={item['content_sha256']}")
    content = s3.read_object(str(image["s3_bucket"]), str(image["s3_key"]), settings.max_image_bytes, "MAX_IMAGE_BYTES")
    url, orientation = image_data_url(content)
    body = InferRequest(task=run["task"], prompt=run["prompt"], image=url, max_tokens=run["max_tokens"], temperature=0)
    result = infer_endpoint(run_endpoint(run), body)
    infer_runs.mark_item_done(pool, item["run_id"], item["content_sha256"], result.text,
                              [region.model_dump(mode="json") for region in result.regions], result.truncated, result.elapsed_ms,
                              orientation)


def build_coco(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Upright bbox_2d xyxy on 0-1000 -> COCO pixel xywh of the stored image; the block's HTML/text goes in `text`."""
    categories: dict[str, int] = {}
    images: list[dict[str, Any]] = []
    annotations: list[dict[str, Any]] = []
    for image_id, item in enumerate(items, start=1):
        width, height = item["width"], item["height"]
        images.append({"id": image_id, "file_name": item["content_sha256"], "width": width, "height": height})
        for order, region in enumerate(item["regions"] or []):
            x1, y1, x2, y2 = raw_frame_bbox(region["bbox_2d"], item.get("orientation", 1))
            box = [round(x1 * width / 1000, 2), round(y1 * height / 1000, 2),
                   round((x2 - x1) * width / 1000, 2), round((y2 - y1) * height / 1000, 2)]
            annotations.append({"id": len(annotations) + 1, "image_id": image_id,
                                "category_id": categories.setdefault(region["label"], len(categories) + 1),
                                "bbox": box, "area": round(box[2] * box[3], 2), "iscrowd": 0,
                                "text": region.get("text") or "", "attributes": {"reading_order": order}})
    return {"images": images, "annotations": annotations,
            "categories": [{"id": identifier, "name": name} for name, identifier in categories.items()]}


def finalize(database: DatabaseConnector, s3: S3Connector, settings: Settings, run: dict[str, Any]) -> None:
    """Every image has an outcome; nothing is committed here, verified images are saved by sync_verified."""
    pool = database._pool
    counts = infer_runs.item_counts(pool, run["run_id"])
    if counts["n_total_items"] and not counts["n_done"]:
        infer_runs.finish_run(pool, run["run_id"], "failed", run["annotation_set_id"], "No image finished successfully; see each image's error")
        return
    failed = counts["n_failed"]
    infer_runs.finish_run(pool, run["run_id"], "done", run["annotation_set_id"],
                          f"{failed}/{counts['n_total_items']} images failed" if failed else None)


def sync_verified(database: DatabaseConnector, s3: S3Connector, settings: Settings, run: dict[str, Any]) -> None:
    pool = database._pool
    run_id = run["run_id"]
    previous = run["verified_set_id"]
    rebuild = previous is None or run["rebuild_requested_at"] is not None
    try:
        items = infer_runs.verified_items(pool, run_id, unsaved_only=not rebuild)
        if not items:
            # Nothing is verified any more: hide the old set instead of committing an empty one.
            if previous is not None:
                database.review_annotation_set(previous, "rejected", run["created_by"])
            infer_runs.finish_sync(pool, run_id, run["snapshot"], None, rebuilt=True)
            return
        # A merge supersedes the current set explicitly; a rebuild gets a fresh name so nothing is inferred to merge into.
        stamp = datetime.now(UTC)
        name = f"infer-{run_id}-verified.json" if not rebuild else f"infer-{run_id}-verified-{stamp:%Y%m%dT%H%M%S%f}.json"
        key = landing_key(s3.raw_root, "model-infer", name, stamp, uuid4().hex)
        s3.put_landing(key, json.dumps(build_coco(items), ensure_ascii=False).encode("utf-8"), "application/json")
        committed = commit_annotation(s3, database, AnnotationCommitRequest(
            annotation_set_id=uuid4(), dataset_id=run["dataset_id"], task=ANNOTATION_TASK[run["task"]],
            annotation_format="coco", media_type="application/json", source_system="model-infer",
            original_name=name, landing_key=key, created_by=run["created_by"],
            assets=[item["content_sha256"] for item in items], supersedes=None if rebuild else previous,
            metadata={"infer_run_id": str(run_id), "endpoint": run["preset"] or run["endpoint_url"], "model": run["model"],
                      "verified": True},
        ), settings.max_annotation_bytes, "accepted")
        if rebuild and previous is not None:
            database.review_annotation_set(previous, "rejected", run["created_by"])
        infer_runs.finish_sync(pool, run_id, run["snapshot"], committed.annotation_set.annotation_set_id, rebuilt=rebuild)
    except Exception as error:
        logger.exception("infer verified sync failed: run_id=%s", run_id)
        infer_runs.fail_sync(pool, run_id, str(error))
