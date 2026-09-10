"""Orchestrator: 1 thread nền trong process storage_api, poll Postgres để
quét PII trên toàn bộ ảnh của 1 dataset qua vision LLM (SEC-07).

Đơn giản hơn prelabel_worker.py: mỗi ảnh chỉ 1 HTTP call đồng bộ (không
session/poll), và không có bước finalize build COCO/freeze version — kết quả
PII là để NGƯỜI xem quyết định, không phải nhãn để train, nên run kết thúc
ngay khi hết item, không tạo annotation set/version nào.

Cùng lý do chọn thread nền thay vì BackgroundTasks/asyncio task như
prelabel_worker.py: resume tự nhiên sau restart bằng cách poll bảng Postgres.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from storage_api import pii_scan_client
from storage_api.database import DatabaseConnector
from storage_api.s3 import S3Connector
from storage_api.settings import Settings

logger = logging.getLogger(__name__)

POLL_IDLE_SECONDS = 5.0
POLL_ITEMS_EMPTY_SECONDS = 2.0
LOOP_ERROR_BACKOFF_SECONDS = 10.0


def start_worker_thread(database: DatabaseConnector, s3: S3Connector, settings: Settings) -> threading.Thread:
    thread = threading.Thread(
        target=_worker_loop, args=(database, s3, settings), name="pii-scan-worker", daemon=True
    )
    thread.start()
    return thread


def _worker_loop(database: DatabaseConnector, s3: S3Connector, settings: Settings) -> None:
    # Đợi schema.sql của MỌI process xong trước khi chạm bảng. Không có rào
    # này, truy vấn đầu tiên của worker có thể khoá vòng với ALTER TABLE trong
    # open() của một process khác và giết cả tiến trình khởi động — xem
    # DatabaseConnector.wait_for_schema().
    database.wait_for_schema()
    lock_connection = None
    while lock_connection is None:
        lock_connection = database.try_acquire_pii_scan_worker_lock()
        if lock_connection is None:
            logger.info("pii scan worker: instance khác đang giữ lock, thử lại sau %ss", POLL_IDLE_SECONDS)
            time.sleep(POLL_IDLE_SECONDS)

    logger.info("pii scan worker: đã giữ advisory lock, bắt đầu vòng lặp")
    try:
        while True:
            try:
                _tick(database, s3, settings)
            except Exception:  # noqa: BLE001 - 1 lỗi lạ không được giết cả thread nền
                logger.exception("pii scan worker: lỗi trong vòng lặp, backoff %ss rồi thử lại", LOOP_ERROR_BACKOFF_SECONDS)
                time.sleep(LOOP_ERROR_BACKOFF_SECONDS)
    finally:
        database.release_pii_scan_worker_lock(lock_connection)


def _tick(database: DatabaseConnector, s3: S3Connector, settings: Settings) -> None:
    run = database.claim_next_running_pii_scan_run()
    if run is None:
        time.sleep(POLL_IDLE_SECONDS)
        return

    run_id = run["run_id"]
    items = database.claim_pii_scan_items(run_id, settings.pii_scan_concurrency * 3)
    if not items:
        if database.pii_scan_run_fully_resolved(run_id):
            _finalize_run(database, run_id)
        else:
            time.sleep(POLL_ITEMS_EMPTY_SECONDS)
        return

    with ThreadPoolExecutor(max_workers=settings.pii_scan_concurrency) as executor:
        futures = {
            executor.submit(_process_item, database, s3, settings, run_id, item): item
            for item in items
        }
        for future in as_completed(futures):
            item = futures[future]
            try:
                future.result()
            except Exception as error:  # noqa: BLE001 - lỗi item không được chặn item khác
                logger.warning(
                    "pii scan item lỗi: run_id=%s content_sha256=%s error=%s",
                    run_id, item["content_sha256"], error,
                )
                database.mark_pii_scan_item_failed(run_id, item["content_sha256"], str(error))


def _process_item(
    database: DatabaseConnector,
    s3: S3Connector,
    settings: Settings,
    run_id: Any,
    item: dict[str, Any],
) -> None:
    image = database.image(bytes.fromhex(item["content_sha256"]))
    if image is None:
        raise RuntimeError(f"image not found for content_sha256={item['content_sha256']!r}")
    image_bytes = s3.read_object(
        str(image["s3_bucket"]), str(image["s3_key"]), settings.max_image_bytes, "MAX_IMAGE_BYTES"
    )
    result = pii_scan_client.scan_image(
        settings.pii_scan_model_url,
        settings.pii_scan_model_token,
        settings.pii_scan_model_name,
        settings.pii_scan_prompt,
        image_bytes,
        str(image["mime"]),
        settings.pii_scan_timeout_seconds,
    )
    has_pii = result.get("has_pii")
    if not isinstance(has_pii, bool):
        raise pii_scan_client.PiiScanClientError(
            f"model response missing boolean has_pii: result={result!r}"
        )
    # Cùng guard chống "hồi sinh" item của run đã bị cancel giữa chừng như
    # prelabel_worker.py::_process_item — check lại NGAY TRƯỚC KHI ghi, không
    # trước khi gọi model (gọi xong bỏ đi vẫn tốn tiền model, nhưng ghi vào
    # 1 run đã cancel mới là sai dữ liệu).
    current_run = database.pii_scan_run(run_id)
    if current_run is None or current_run["status"] == "cancelled":
        return
    database.mark_pii_scan_item_done(run_id, item["content_sha256"], has_pii, result)


def _finalize_run(database: DatabaseConnector, run_id: Any) -> None:
    run = database.pii_scan_run(run_id)
    if run is None:
        return
    error_msg = None
    if run["n_failed"] > 0:
        error_msg = f"{run['n_failed']}/{run['n_total']} ảnh quét lỗi (đã hết số lần thử lại)"
    database.finish_pii_scan_run(run_id, "done", error_msg)
