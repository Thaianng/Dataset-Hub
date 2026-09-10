"""Client HTTP gọi IDP-Prelabel-Pipeline (service OCR+layout riêng).

Không publish thẳng vào RabbitMQ nội bộ của IDP: message lỗi handler ở đó tự
requeue vô hạn (không dead-letter, không giới hạn số lần thử) — rủi ro loop
mãi nếu 1 ảnh lỗi permanent (file hỏng, không phải lỗi tạm). Gọi qua HTTP để
storage_api tự kiểm soát retry ở tầng của mình (bảng prelabel_run_items),
đúng mẫu ingest_source_items đã có.

`requests` (sync), không `httpx.AsyncClient`: storage_api gần như toàn bộ
sync (`def`, ThreadPoolExecutor cho song song hoá I/O), giữ nhất quán style.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)


class PrelabelClientError(Exception):
    pass


class PrelabelCancelled(PrelabelClientError):
    pass


def submit_image(base_url: str, image_bytes: bytes, filename: str, timeout: float) -> str:
    """POST /predict/chandra?background_task=1 -> session_id."""
    response = requests.post(
        f"{base_url}/predict/chandra",
        params={"background_task": 1},
        files={"file": (filename, image_bytes)},
        timeout=timeout,
    )
    if response.status_code != 202:
        raise PrelabelClientError(
            f"submit failed: status={response.status_code}, body={response.text[:500]!r}"
        )
    session_id = response.json().get("session_id")
    if not session_id:
        raise PrelabelClientError(f"submit response missing session_id: body={response.text[:500]!r}")
    return str(session_id)


def poll_until_done(base_url: str, session_id: str, poll_interval: float, overall_timeout: float) -> None:
    """Poll GET /sessions/{id} tới completed/completed_with_errors. `failed`
    hoặc quá overall_timeout -> raise, tầng gọi (prelabel_worker) retry item."""
    deadline = time.monotonic() + overall_timeout
    while True:
        response = requests.get(f"{base_url}/sessions/{session_id}", timeout=10.0)
        response.raise_for_status()
        status = response.json().get("status")
        if status in ("completed", "completed_with_errors"):
            return
        if status == "failed":
            raise PrelabelClientError(f"session failed: session_id={session_id}")
        if status == "cancelled":
            raise PrelabelCancelled(f"session cancelled: session_id={session_id}")
        if time.monotonic() > deadline:
            raise PrelabelClientError(f"session timed out: session_id={session_id}, status={status}")
        time.sleep(poll_interval)


def fetch_result(base_url: str, session_id: str, timeout: float, max_wait_seconds: float = 15.0) -> dict[str, Any]:
    """IDP từng cập nhật status='completed' trên Redis TRƯỚC KHI
    `_run_background()` ghi xong `_store_user_request_result()` + `_store_result()`
    lên MinIO — khoảng hở đó gây 409 kéo dài tới hàng chục giây, đã sửa tận gốc
    bên IDP (app/services/jobs.py: status completed/completed_with_errors giờ chỉ
    set SAU khi `_store_result()` xong, xem `finalize_status` trong `_process()`).
    409 ở đây giờ chỉ còn do độ trễ ghi Redis bình thường (mili giây) sau khi
    `poll_until_done()` đã thấy status xong — vẫn retry ngắn cho chắc, không cần
    chờ lâu như trước nữa."""
    deadline = time.monotonic() + max_wait_seconds
    last_error = PrelabelClientError(f"result not ready: session_id={session_id}")
    while time.monotonic() < deadline:
        response = requests.get(f"{base_url}/sessions/{session_id}/result", timeout=timeout)
        if response.status_code == 409:
            time.sleep(0.5)
            continue
        response.raise_for_status()
        return response.json()
    raise last_error


def process_one_image(
    base_url: str,
    image_bytes: bytes,
    filename: str,
    poll_interval: float,
    submit_timeout: float,
    session_timeout: float,
) -> tuple[str, dict[str, Any]]:
    """Toàn bộ vòng đời 1 ảnh — chạy trong 1 thread của ThreadPoolExecutor.
    Trả (session_id, PredictResult) để tầng gọi ghi session_id vào DB cho debug."""
    session_id = submit_image(base_url, image_bytes, filename, submit_timeout)
    poll_until_done(base_url, session_id, poll_interval, session_timeout)
    result = fetch_result(base_url, session_id, submit_timeout)
    return session_id, result


def cancel_session(base_url: str, session_id: str, timeout: float) -> None:
    last_error: Exception = PrelabelClientError(
        f"cancel request did not run: session_id={session_id!r}"
    )
    for attempt in range(1, 4):
        try:
            response = requests.post(
                f"{base_url}/sessions/{session_id}/cancel",
                timeout=timeout,
            )
            if response.status_code == 409:
                return
            if response.status_code != 200:
                raise PrelabelClientError(
                    f"cancel failed: session_id={session_id!r}, status={response.status_code}, "
                    f"body={response.text[:500]!r}"
                )
            return
        except (requests.RequestException, PrelabelClientError) as error:
            last_error = error
            logger.warning(
                "prelabel session cancel failed",
                extra={"session_id": session_id, "attempt": attempt, "error": str(error)},
            )
            if attempt < 3:
                time.sleep(0.5 * attempt)
    raise last_error
