"""Run endpoint prelabel, commit COCO labels and freeze an immutable dataset version.

Database claims survive restarts. One advisory lock prevents multiple instances
from running the worker loop concurrently.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from uuid import UUID, uuid4
from pydantic import JsonValue

from storage_api.prelabel_endpoint import prelabel_slots
from storage_api.annotation import commit_annotation
from storage_api.database import DatabaseConnector
from storage_api.models import AnnotationCommitRequest
from storage_api.deps import StorageContext
from storage_api.iceberg import IcebergConnector
from storage_api.infer_worker import build_coco as build_endpoint_coco
from storage_api.inference_geometry import LAYOUT_ERROR_PREFIX
from storage_api.ivp import InferResult
from storage_api.prelabel_endpoint import (
    PrelabelEndpointConfig, PrelabelRetryState, checked_preview_result, claim_preview, fail_preview, finish_preview,
    infer_dataset_image, prelabel_correction_config,
)
from storage_api.prelabel_version import release_prelabel_version
from storage_api.s3 import S3Connector, landing_key
from storage_api.settings import Settings

logger = logging.getLogger(__name__)

POLL_IDLE_SECONDS = 0.5
WORKER_LOCK_WAIT_SECONDS = 5.0
POLL_ITEMS_EMPTY_SECONDS = 2.0
LOOP_ERROR_BACKOFF_SECONDS = 10.0
# Allow the endpoint HTTP timeout (600 seconds) plus image storage and preparation.
CLAIM_TIMEOUT_SECONDS = 900.0


def start_worker_thread(
    database: DatabaseConnector,
    s3: S3Connector,
    settings: Settings,
    iceberg: IcebergConnector,
) -> threading.Thread:
    thread = threading.Thread(
        target=_worker_loop, args=(database, s3, settings, iceberg), name="prelabel-worker", daemon=True
    )
    thread.start()
    return thread


def _worker_loop(
    database: DatabaseConnector,
    s3: S3Connector,
    settings: Settings,
    iceberg: IcebergConnector,
) -> None:
    # Đợi schema.sql của MỌI process xong trước khi chạm bảng. Không có rào
    # này, truy vấn đầu tiên của worker có thể khoá vòng với ALTER TABLE trong
    # open() của một process khác và giết cả tiến trình khởi động — xem
    # DatabaseConnector.wait_for_schema().
    database.wait_for_schema()
    lock_connection = None
    while lock_connection is None:
        lock_connection = database.try_acquire_prelabel_worker_lock()
        if lock_connection is None:
            logger.info("prelabel worker: instance khác đang giữ lock, thử lại sau %ss", WORKER_LOCK_WAIT_SECONDS)
            time.sleep(WORKER_LOCK_WAIT_SECONDS)

    logger.info("prelabel worker: đã giữ advisory lock, bắt đầu vòng lặp")
    try:
        while True:
            try:
                _tick(database, s3, settings, iceberg)
            except Exception:
                logger.exception("prelabel worker: lỗi trong vòng lặp, backoff %ss rồi thử lại", LOOP_ERROR_BACKOFF_SECONDS)
                time.sleep(LOOP_ERROR_BACKOFF_SECONDS)
    finally:
        database.release_prelabel_worker_lock(lock_connection)


def _tick(
    database: DatabaseConnector,
    s3: S3Connector,
    settings: Settings,
    iceberg: IcebergConnector,
) -> None:
    preview = claim_preview(database._pool)
    if preview is not None:
        try:
            result = infer_dataset_image(database, s3, settings, preview.config, preview.content_sha256)
            for replica in preview.config.additional_endpoints:
                replica_config = preview.config.model_copy(update={"preset": None, "url": replica.url,
                                                                   "additional_endpoints": []})
                replica_result = infer_dataset_image(database, s3, settings, replica_config, preview.content_sha256)
                checked_preview_result(replica_result)
            if preview.claimed_at is None:
                raise RuntimeError(f"Claimed preview has no claim timestamp: preview_id={preview.preview_id}")
            queue_ms = max(0, round((preview.claimed_at - preview.created_at).total_seconds() * 1000))
            if result.timings is not None:
                result = result.model_copy(update={"elapsed_ms": result.elapsed_ms + queue_ms,
                    "timings": result.timings.model_copy(update={"queue_ms": queue_ms})})
            if not result.truncated:
                checked_preview_result(result)
            finish_preview(database._pool, preview.preview_id, result)
        except Exception as error:
            logger.exception("prelabel.preview_failed", extra={"preview_id": str(preview.preview_id)})
            fail_preview(database._pool, preview.preview_id, str(error))
        return
    run = database.claim_next_running_prelabel_run()
    if run is None:
        time.sleep(POLL_IDLE_SECONDS)
        return

    run_id = run["run_id"]
    if run.get("endpoint_config") is None:
        database.finish_prelabel_run(
            run_id, "failed", run["annotation_set_id"], run["dataset_version"],
            "The IDP prelabel pipeline has been removed. Preview an image with a custom endpoint and start a new run.",
        )
        return
    endpoint_config = PrelabelEndpointConfig.model_validate(run["endpoint_config"])
    # Claim no more than the executor can start. Pause then has a strict,
    # understandable boundary: only requests already running may complete.
    slots = prelabel_slots(endpoint_config, settings.prelabel_concurrency)
    items = database.claim_prelabel_items(run_id, len(slots), CLAIM_TIMEOUT_SECONDS)
    if not items:
        if database.prelabel_run_fully_resolved(run_id):
            _finalize_run(database, s3, settings, run_id, iceberg)
        else:
            time.sleep(POLL_ITEMS_EMPTY_SECONDS)
        return

    with ThreadPoolExecutor(max_workers=len(slots)) as executor:
        futures = {
            executor.submit(_process_endpoint_item, database, s3, settings, slot, run_id, item): item
            for slot, item in zip(slots, items)
        }
        for future in as_completed(futures):
            item = futures[future]
            try:
                future.result()
            except Exception as error:  # noqa: BLE001 - lỗi item không được chặn item khác
                logger.warning(
                    "prelabel.item_failed",
                    extra={"run_id": str(run_id), "content_sha256": item["content_sha256"], "error": str(error)},
                )
                database.mark_prelabel_item_failed(run_id, item["content_sha256"], str(error))


def _process_endpoint_item(
    database: DatabaseConnector, s3: S3Connector, settings: Settings,
    config: PrelabelEndpointConfig, run_id: UUID, item: dict[str, JsonValue],
) -> None:
    content_sha256 = str(item["content_sha256"])
    retry = PrelabelRetryState.model_validate(item)
    if retry.retry_count > 0 and retry.error_msg is not None and retry.error_msg.startswith(LAYOUT_ERROR_PREFIX):
        config = prelabel_correction_config(config, retry.error_msg, retry.retry_count + 1)
        logger.warning("prelabel.validation_retry", extra={"run_id": str(run_id),
            "content_sha256": content_sha256, "attempt": retry.retry_count + 1,
            "validation_error": retry.error_msg})
    result = infer_dataset_image(database, s3, settings, config, content_sha256)
    checked_preview_result(result)
    current = database.prelabel_run(run_id)
    if current is None or current["status"] == "cancelled":
        return
    key = landing_key(s3.raw_root, "model-prelabel", f"{content_sha256}.json", datetime.now(UTC), uuid4().hex)
    s3.put_landing(key, result.model_dump_json().encode("utf-8"), "application/json")
    database.mark_prelabel_item_done(run_id, content_sha256, key)


def _finalize_run(
    database: DatabaseConnector,
    s3: S3Connector,
    settings: Settings,
    run_id: UUID,
    iceberg: IcebergConnector,
) -> None:
    if not database.mark_prelabel_run_merging(run_id):
        return
    run = database.prelabel_run(run_id)
    if run is None:
        return
    endpoint_config = PrelabelEndpointConfig.model_validate(run["endpoint_config"])

    done_items = database.done_prelabel_items(run_id)
    if not done_items:
        database.finish_prelabel_run(
            run_id, "failed", None, None,
            f"no images processed successfully: n_total={run['n_total']}, n_failed={run['n_failed']}",
        )
        return

    committed_annotation_set_id = run["annotation_set_id"]
    try:
        if committed_annotation_set_id is not None:
            version = release_prelabel_version(StorageContext(settings, database, s3, iceberg), run_id,
                f"prelabel-{run_id}", run["created_by"], None)
            database.finish_prelabel_run(run_id, "done", committed_annotation_set_id, version.dataset_version, run["error_msg"])
            return
        endpoint_images: list[dict[str, JsonValue]] = []
        for row in done_items:
            content = s3.read_object(s3.bucket, row["result_landing_key"], settings.max_annotation_bytes, "MAX_ANNOTATION_BYTES")
            result = InferResult.model_validate_json(content)
            endpoint_images.append({"content_sha256": row["content_sha256"], "width": row["width"], "height": row["height"],
                "regions": [region.model_dump(mode="json") for region in result.regions]})

        coco_document = build_endpoint_coco(endpoint_images)
        coco_bytes = json.dumps(coco_document).encode("utf-8")
        moment = datetime.now(UTC)
        coco_landing_key = landing_key(s3.raw_root, "idp-prelabel", f"prelabel-{run_id}.json", moment, uuid4().hex)
        s3.put_landing(coco_landing_key, coco_bytes, "application/json")

        commit_request = AnnotationCommitRequest(
            annotation_set_id=uuid4(),
            dataset_id=run["dataset_id"],
            task="text-detection" if endpoint_config.task == "text-detection" else "object-detection",
            annotation_format="coco",
            media_type="application/json",
            source_system="idp-prelabel",
            original_name=f"prelabel-{run_id}.json",
            landing_key=coco_landing_key,
            created_by=run["created_by"],
            assets=[row["content_sha256"] for row in done_items],
            metadata={"prelabel_run_id": str(run_id), "endpoint": run.get("endpoint_config"),
                "retry_of_run_id": str(run["retry_of_run_id"]) if run.get("retry_of_run_id") is not None else None},
        )
        commit_result = commit_annotation(
            s3, database, commit_request, settings.max_annotation_bytes, "accepted"
        )
        committed_annotation_set_id = commit_result.annotation_set.annotation_set_id

        error_msg = None
        if run["n_failed"] > 0:
            error_msg = f"{run['n_failed']}/{run['n_total']} ảnh lỗi, annotation set chỉ gồm ảnh xử lý thành công"
        database.finish_prelabel_run(run_id, "merging", committed_annotation_set_id, None, error_msg)
        version = release_prelabel_version(StorageContext(settings, database, s3, iceberg), run_id,
            f"prelabel-{run_id}", run["created_by"], None)
        database.finish_prelabel_run(run_id, "done", committed_annotation_set_id, version.dataset_version, error_msg)
    except Exception as error:
        logger.exception("prelabel finalize lỗi: run_id=%s", run_id)
        detail = str(error)
        if committed_annotation_set_id is not None:
            detail += f"; annotation_set_id={committed_annotation_set_id} was committed before the failure"
        database.finish_prelabel_run(run_id, "failed", committed_annotation_set_id, None, detail)
