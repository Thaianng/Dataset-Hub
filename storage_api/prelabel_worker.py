"""Orchestrator: 1 thread nền trong process storage_api, poll Postgres để
chạy IDP-Prelabel-Pipeline hàng loạt trên ảnh của 1 dataset, gộp kết quả
thành 1 annotation set COCO rồi freeze 1 version mới.

Vì sao 1 thread nền thay vì BackgroundTasks/endpoint "step" kiểu NiFi/asyncio
task: BackgroundTasks chết theo request, không resume được nếu process
restart; endpoint "step" thừa phức tạp khi việc chỉ là gọi HTTP; asyncio task
lệch style sync toàn bộ codebase. Thread nền poll bảng Postgres tự nhiên
resume sau restart, đúng tinh thần claim_source_items() đã có cho NiFi.

Advisory lock (WORKER_LOCK_KEY) đảm bảo chỉ 1 instance storage_api thực sự
chạy vòng lặp này nếu sau này scale nhiều instance — mỗi instance vẫn tự
spawn thread, nhưng chỉ 1 thắng lock nên không tranh chấp claim.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from storage_api import prelabel_coco
from storage_api.annotation import commit_annotation
from storage_api.database import DatabaseConnector
from storage_api.models import AnnotationCommitRequest, FreezeVersionRequest, VersionSelector
from storage_api import prelabel_client
from storage_api.prelabel_coco import PrelabelResponseSchema
from storage_api.s3 import S3Connector, landing_key
from storage_api.settings import Settings
from storage_api.iceberg import IcebergConnector
from storage_api.versioning import freeze_version

logger = logging.getLogger(__name__)

POLL_IDLE_SECONDS = 5.0
POLL_ITEMS_EMPTY_SECONDS = 2.0
LOOP_ERROR_BACKOFF_SECONDS = 10.0


@dataclass(frozen=True)
class _PrelabelRuntimeConfig:
    """Snapshot của prelabel_config (bảng DB, sửa qua UI admin) hoặc — nếu
    bảng trống — Settings từ .env. Đọc 1 LẦN mỗi _tick(), không phải mỗi
    item: admin đổi provider giữa chừng một run dài chỉ ảnh hưởng từ tick kế
    tiếp, không xé một run đang chạy dở ra hai provider khác nhau."""

    base_url: str
    concurrency: int
    poll_interval_seconds: float
    submit_timeout_seconds: float
    session_timeout_seconds: float
    schema: PrelabelResponseSchema


def _load_runtime_config(database: DatabaseConnector, settings: Settings) -> _PrelabelRuntimeConfig:
    row = database.prelabel_config()
    if row is None:
        return _PrelabelRuntimeConfig(
            base_url=settings.idp_prelabel_url,
            concurrency=settings.prelabel_concurrency,
            poll_interval_seconds=settings.prelabel_poll_interval_seconds,
            submit_timeout_seconds=settings.prelabel_submit_timeout_seconds,
            session_timeout_seconds=settings.prelabel_session_timeout_seconds,
            schema=settings.prelabel_schema,
        )
    # database.prelabel_response_schema() đọc lại cùng bảng lần nữa — chấp
    # nhận được vì _load_runtime_config chạy 1 lần mỗi _tick (không phải mỗi
    # item), đổi lại dùng chung đúng 1 chỗ map field->PrelabelResponseSchema
    # thay vì lặp lại ở đây (xem db/prelabel_config.py::_row_to_schema).
    return _PrelabelRuntimeConfig(
        base_url=row["base_url"],
        concurrency=row["concurrency"],
        poll_interval_seconds=row["poll_interval_seconds"],
        submit_timeout_seconds=row["submit_timeout_seconds"],
        session_timeout_seconds=row["session_timeout_seconds"],
        schema=database.prelabel_response_schema(settings.prelabel_schema),
    )


def start_worker_thread(
    database: DatabaseConnector,
    s3: S3Connector,
    iceberg: IcebergConnector,
    settings: Settings,
) -> threading.Thread:
    thread = threading.Thread(
        target=_worker_loop, args=(database, s3, iceberg, settings), name="prelabel-worker", daemon=True
    )
    thread.start()
    return thread


def _worker_loop(
    database: DatabaseConnector,
    s3: S3Connector,
    iceberg: IcebergConnector,
    settings: Settings,
) -> None:
    lock_connection = None
    while lock_connection is None:
        lock_connection = database.try_acquire_prelabel_worker_lock()
        if lock_connection is None:
            logger.info("prelabel worker: instance khác đang giữ lock, thử lại sau %ss", POLL_IDLE_SECONDS)
            time.sleep(POLL_IDLE_SECONDS)

    logger.info("prelabel worker: đã giữ advisory lock, bắt đầu vòng lặp")
    try:
        while True:
            try:
                _tick(database, s3, iceberg, settings)
            except Exception:  # noqa: BLE001 - 1 lỗi lạ không được giết cả thread nền
                logger.exception("prelabel worker: lỗi trong vòng lặp, backoff %ss rồi thử lại", LOOP_ERROR_BACKOFF_SECONDS)
                time.sleep(LOOP_ERROR_BACKOFF_SECONDS)
    finally:
        database.release_prelabel_worker_lock(lock_connection)


def _tick(
    database: DatabaseConnector,
    s3: S3Connector,
    iceberg: IcebergConnector,
    settings: Settings,
) -> None:
    run = database.claim_next_running_prelabel_run()
    if run is None:
        time.sleep(POLL_IDLE_SECONDS)
        return

    # 1 lần mỗi tick, không mỗi item — xem docstring _PrelabelRuntimeConfig.
    runtime = _load_runtime_config(database, settings)
    run_id = run["run_id"]
    claim_timeout = runtime.session_timeout_seconds * 1.5
    items = database.claim_prelabel_items(run_id, runtime.concurrency * 3, claim_timeout)
    if not items:
        if database.prelabel_run_fully_resolved(run_id):
            _finalize_run(database, s3, iceberg, settings, runtime.schema, run_id)
        else:
            time.sleep(POLL_ITEMS_EMPTY_SECONDS)
        return

    with ThreadPoolExecutor(max_workers=runtime.concurrency) as executor:
        futures = {
            executor.submit(_process_item, database, s3, settings, runtime, run_id, item): item
            for item in items
        }
        for future in as_completed(futures):
            item = futures[future]
            try:
                future.result()
            except Exception as error:  # noqa: BLE001 - lỗi item không được chặn item khác
                logger.warning(
                    "prelabel item lỗi: run_id=%s content_sha256=%s error=%s",
                    run_id, item["content_sha256"], error,
                )
                database.mark_prelabel_item_failed(run_id, item["content_sha256"], str(error))


def _process_item(
    database: DatabaseConnector,
    s3: S3Connector,
    settings: Settings,
    runtime: _PrelabelRuntimeConfig,
    run_id: Any,
    item: dict[str, Any],
) -> None:
    image = database.image(bytes.fromhex(item["content_sha256"]))
    if image is None:
        raise RuntimeError(f"image not found for content_sha256={item['content_sha256']!r}")
    image_bytes = s3.read_object(
        str(image["s3_bucket"]), str(image["s3_key"]), settings.max_image_bytes, "MAX_IMAGE_BYTES"
    )
    session_id = prelabel_client.submit_image(
        runtime.base_url,
        image_bytes,
        item["original_name"],
        runtime.submit_timeout_seconds,
    )
    attached = database.attach_prelabel_session(
        run_id, item["content_sha256"], session_id
    )
    if not attached:
        prelabel_client.cancel_session(runtime.base_url, session_id, runtime.submit_timeout_seconds)
        raise prelabel_client.PrelabelCancelled(
            f"run was cancelled before provider session attach: run_id={run_id!s}, session_id={session_id!r}"
        )
    prelabel_client.poll_until_done(
        runtime.base_url,
        session_id,
        runtime.poll_interval_seconds,
        runtime.session_timeout_seconds,
    )
    result = prelabel_client.fetch_result(
        runtime.base_url, session_id, runtime.submit_timeout_seconds
    )
    current_run = database.prelabel_run(run_id)
    if current_run is None or current_run["status"] == "cancelled":
        return
    moment = datetime.now(UTC)
    key = landing_key(s3.raw_root, "idp-prelabel", f"{item['content_sha256']}.json", moment, uuid4().hex)
    s3.put_landing(key, json.dumps(result).encode("utf-8"), "application/json")
    database.mark_prelabel_item_done(run_id, item["content_sha256"], session_id, key)


def _finalize_run(
    database: DatabaseConnector,
    s3: S3Connector,
    iceberg: IcebergConnector,
    settings: Settings,
    schema: PrelabelResponseSchema,
    run_id: Any,
) -> None:
    if not database.mark_prelabel_run_merging(run_id):
        return
    run = database.prelabel_run(run_id)
    if run is None:
        return

    done_items = database.done_prelabel_items(run_id)
    if not done_items:
        database.finish_prelabel_run(
            run_id, "failed", None, None,
            f"no images processed successfully: n_total={run['n_total']}, n_failed={run['n_failed']}",
        )
        return

    committed_annotation_set_id: Any = None
    try:
        images: list[tuple[str, str, int, int, list[dict[str, Any]]]] = []
        for row in done_items:
            content = s3.read_object(s3.bucket, row["result_landing_key"], settings.max_annotation_bytes, "MAX_ANNOTATION_BYTES")
            envelope = json.loads(content)
            boxes = prelabel_coco.boxes_from_idp_result(envelope, schema)
            images.append((row["content_sha256"], row["original_name"], row["width"], row["height"], boxes))

        coco_document = prelabel_coco.build_coco(images)
        coco_bytes = json.dumps(coco_document).encode("utf-8")
        moment = datetime.now(UTC)
        coco_landing_key = landing_key(s3.raw_root, "idp-prelabel", f"prelabel-{run_id}.json", moment, uuid4().hex)
        s3.put_landing(coco_landing_key, coco_bytes, "application/json")

        commit_request = AnnotationCommitRequest(
            annotation_set_id=uuid4(),
            dataset_id=run["dataset_id"],
            task="object-detection",
            annotation_format="coco",
            media_type="application/json",
            source_system="idp-prelabel",
            original_name=f"prelabel-{run_id}.json",
            landing_key=coco_landing_key,
            created_by=run["created_by"],
            assets=[row["content_sha256"] for row in done_items],
            metadata={"prelabel_run_id": str(run_id)},
        )
        commit_result = commit_annotation(s3, database, commit_request, settings.max_annotation_bytes)
        committed_annotation_set_id = commit_result.annotation_set.annotation_set_id

        dataset_row = database.dataset(run["dataset_id"])
        if dataset_row is None:
            raise RuntimeError(f"dataset disappeared during finalize: dataset_id={run['dataset_id']!r}")
        # 4 hex đầu của run_id (UUID) chống đụng PRIMARY KEY (dataset_name,
        # dataset_version): rút timestamp xuống tới phút thì 2 run prelabel
        # của CÙNG dataset hoàn tất trong cùng phút sẽ trùng tên nếu không có
        # phần này — và ConflictError ở đây làm cả run bị đánh dấu "failed"
        # dù annotation set đã commit xong (xem except bên dưới).
        dataset_version = f"prelabel-{moment.strftime('%y%m%d-%H%M')}-{run_id.hex[:4]}"
        # apply_random_fallback=False: prelabel tự freeze thay người dùng,
        # người dùng chưa từng xác nhận muốn chia train/val/test theo tỷ lệ
        # nào — cùng lý do maybe_auto_freeze() trong ingest.py dùng False.
        # Mặc định True (không truyền) sẽ random-hash 80/10/10 cho MỌI ảnh
        # chưa có split gốc, xảy ra ở mọi run trước đây dù không ai yêu cầu.
        freeze_version(
            s3,
            database,
            iceberg,
            FreezeVersionRequest(
                dataset_name=str(dataset_row["slug"]),
                dataset_version=dataset_version,
                dataset_id=run["dataset_id"],
                created_by=run["created_by"],
                selector=VersionSelector(dataset_id=run["dataset_id"]),
            ),
            apply_random_fallback=False,
        )

        error_msg = None
        if run["n_failed"] > 0:
            error_msg = f"{run['n_failed']}/{run['n_total']} ảnh lỗi, annotation set chỉ gồm ảnh xử lý thành công"
        database.finish_prelabel_run(
            run_id, "done", commit_result.annotation_set.annotation_set_id, dataset_version, error_msg,
        )
    except Exception as error:  # noqa: BLE001 - báo lỗi rõ trên run, giữ nguyên item đã done để debug
        logger.exception("prelabel finalize lỗi: run_id=%s", run_id)
        # commit_annotation() có thể đã thành công (annotation set đã ghi DB/S3)
        # trước khi freeze_version() lỗi — 2 bước này không phải 1 transaction
        # nên không tự rollback. Ghi rõ annotation_set_id đã tạo để dọn tay.
        detail = str(error)
        if committed_annotation_set_id is not None:
            detail += f"; annotation_set_id={committed_annotation_set_id} đã commit trước khi lỗi, chưa freeze version"
        database.finish_prelabel_run(run_id, "failed", None, None, detail)
