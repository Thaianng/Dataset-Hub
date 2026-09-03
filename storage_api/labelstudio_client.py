"""Client HTTP gọi Label Studio (module gán nhãn tự deploy riêng, xem
compose.yaml service `labelstudio`).

Auth: Label Studio bắt buộc Keycloak OIDC ở tầng UI, nhưng API vẫn nhận JWT
access token qua `Authorization: Bearer`. storage-api giữ 1 refresh token
của 1 tài khoản service (bootstrap 1 lần, xem scripts/bootstrap_keycloak.py),
đổi lấy access token mới trước MỖI lần gọi — đã xác nhận bằng test thật trên
instance ngoài: access token chỉ sống ~5 phút, refresh token thì gần như vô
hạn (exp ~ năm 2226). Không cache access token trong process: gọi
`POST /api/token/refresh/` rẻ, còn cache sai (token hết hạn giữa chừng một
batch dài) tốn công xử lý hơn nhiều so với gọi lại.

`requests` (sync), giữ nhất quán style với prelabel_client.py — storage_api
không dùng asyncio, song song hoá bằng ThreadPoolExecutor khi cần.

Định dạng ảnh trong Task.data: đã test thật (project tạm trên instance
ngoài, đã xoá) và xác nhận COCO export của Label Studio tự sinh
`file_name = images/<8-hex>__<basename của URL gốc>` — KHÔNG giữ lại tên gốc
đầy đủ, chỉ giữ basename cuối URL. Vì vậy payload mà tầng provision đưa vào
`push_tasks()` bắt buộc dùng URL có basename = `<content_sha256 hex, 64 ký tự,
không đuôi file>` (route proxy media của storage-api tự lo phần presigned/
redirect thật, xem routers/labelstudio_bridge.py). Client này chỉ chuyển tiếp
task đã được tầng gọi chuẩn hoá, gồm cả prediction nếu dataset có COCO active.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import requests
from pydantic import JsonValue

logger = logging.getLogger(__name__)
REQUEST_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 0.5

# Số task tối đa trong MỘT lần POST /import. Không liên quan tới sức chứa của
# một project (LABELSTUDIO_MAX_TASKS_PER_PROJECT) — đó là "một người nhận bao
# nhiêu việc", còn đây là "một request tải bao nhiêu byte". Tách hai khái niệm
# này là điều kiện để nâng sức chứa project lên 10.000 mà không phải nới
# timeout: 500 task kèm prediction ≈ 2 MB, đi lọt 30 giây rất thoải mái.
IMPORT_BATCH_TASKS = 10**9

# `images/<8 hex>__<content_sha256 hex>` — xem docstring module. Basename
# KHÔNG mang đuôi file: route media proxy trả RedirectResponse sang presigned
# URL S3 thật, trình duyệt/Label Studio dựa vào Content-Type response chứ
# không phải đuôi URL để hiển thị ảnh, nên không cần đoán mime -> extension.
COCO_FILE_NAME_PATTERN = re.compile(r"^images/[0-9a-f]{8}__(?P<content_sha256>[0-9a-f]{64})$")


class LabelStudioClientError(Exception):
    pass


class LabelStudioAuthError(LabelStudioClientError):
    """Refresh token bị từ chối (hết hạn/blacklist) — cần bootstrap lại tài khoản service."""


@dataclass(frozen=True)
class LabelStudioConfig:
    base_url: str  # không có dấu / cuối, ví dụ http://labelstudio:8000
    refresh_token: str
    timeout_seconds: float = 30.0


def _raise_for_status(response: requests.Response, action: str) -> None:
    if response.status_code >= 400:
        raise LabelStudioClientError(
            f"{action} failed: status={response.status_code}, body={response.text[:500]!r}"
        )


def _send_with_retry(
    send: Callable[[], requests.Response], action: str, attempts: int
) -> requests.Response:
    last_error: LabelStudioClientError | None = None
    for attempt in range(1, attempts + 1):
        try:
            response = send()
        except requests.RequestException as error:
            last_error = LabelStudioClientError(
                f"{action} request failed: attempt={attempt}/{attempts}, error={error}"
            )
        else:
            if response.status_code < 500:
                return response
            last_error = LabelStudioClientError(
                f"{action} failed: attempt={attempt}/{attempts}, "
                f"status={response.status_code}, body={response.text[:500]!r}"
            )
        if attempt < attempts:
            logger.warning(
                "labelstudio request failed; retrying",
                extra={"action": action, "attempt": attempt, "attempts": attempts},
            )
            time.sleep(RETRY_DELAY_SECONDS * attempt)
    assert last_error is not None
    raise last_error


def get_access_token(config: LabelStudioConfig) -> str:
    """POST /api/token/refresh/ -> access token mới. Raise LabelStudioAuthError
    nếu refresh token bị từ chối (401/403) — khác lỗi tạm thời khác, tầng gọi
    nên dừng lại và báo vận hành thay vì retry."""
    response = _send_with_retry(
        lambda: requests.post(
            f"{config.base_url}/api/token/refresh/",
            json={"refresh": config.refresh_token},
            timeout=config.timeout_seconds,
        ),
        "token refresh",
        REQUEST_ATTEMPTS,
    )
    if response.status_code in (401, 403):
        raise LabelStudioAuthError(
            f"refresh token rejected: status={response.status_code}, body={response.text[:500]!r}"
        )
    _raise_for_status(response, "token refresh")
    access = response.json().get("access")
    if not access:
        raise LabelStudioClientError(f"token refresh response missing access: body={response.text[:500]!r}")
    return str(access)


def _auth_headers(config: LabelStudioConfig) -> dict[str, str]:
    access = get_access_token(config)
    return {"Authorization": f"Bearer {access}"}


def create_project(config: LabelStudioConfig, title: str, label_config: str) -> int:
    """POST /api/projects/ -> project id."""
    response = _send_with_retry(
        lambda: requests.post(
            f"{config.base_url}/api/projects/",
            headers=_auth_headers(config),
            json={"title": title, "label_config": label_config},
            timeout=config.timeout_seconds,
        ),
        "create project",
        REQUEST_ATTEMPTS,
    )
    _raise_for_status(response, "create project")
    project_id = response.json().get("id")
    if project_id is None:
        raise LabelStudioClientError(f"create project response missing id: body={response.text[:500]!r}")
    return int(project_id)


def push_tasks(
    config: LabelStudioConfig,
    project_id: int,
    tasks: list[dict[str, JsonValue]],
) -> dict[str, Any]:
    """Import fully constructed task payloads into one Label Studio project.

    Chia thành nhiều request theo IMPORT_BATCH_TASKS thay vì đẩy cả danh sách
    trong MỘT POST. Lý do là kích thước, không phải số lượng: mỗi task mang
    theo `predictions` dựng từ COCO đang active, và với bộ layout thật (trung
    bình 15 box/ảnh) thì 10.000 task ≈ 37 MB JSON. Một POST 37 MB phải chui
    lọt `timeout_seconds` = 30 giây, và khi nó timeout thì KHÔNG BIẾT được
    Label Studio đã nuốt bao nhiêu — _send_with_retry sẽ thử lại cả cục, có
    thể tạo task trùng.

    Label Studio tự nó không phải giới hạn (DATA_UPLOAD_MAX_MEMORY_SIZE =
    250 MB, TASKS_MAX_NUMBER = 1.000.000); nút thắt nằm ở phía client này.
    Chia nhỏ giữ mỗi request ở mức vài MB nên vừa thoải mái trong 30 giây, vừa
    khiến một lần thử lại chỉ lặp lại đúng lô đó.

    Caller (routers/labelstudio_bridge.py::_push_chunk) chỉ ghi
    "đã giao ảnh cho project" SAU KHI hàm này trả về, nên một lô hỏng giữa
    chừng để lại phần đã đẩy như task thật trong project, còn phần chưa đẩy
    vẫn nằm ở "chưa giao cho ai" và lần provision sau nhặt tiếp — cùng mô hình
    tiếp-tục-được đã có sẵn ở tầng shard.
    """
    if not tasks:
        return {"task_count": 0}
    # Lấy access token MỘT LẦN cho cả vòng lặp, không để _auth_headers() chạy
    # trong từng lambda: mỗi lần gọi nó là một POST /api/token/refresh riêng,
    # nên một lô 10.000 task sẽ kéo theo 20 lần refresh thừa. Token sống thừa
    # sức cho một lượt import.
    headers = _auth_headers(config)
    totals: dict[str, Any] = {"task_count": 0}
    for offset in range(0, len(tasks), IMPORT_BATCH_TASKS):
        batch = tasks[offset : offset + IMPORT_BATCH_TASKS]
        response = _send_with_retry(
            lambda batch=batch: requests.post(
                f"{config.base_url}/api/projects/{project_id}/import",
                headers=headers,
                json=batch,
                timeout=config.timeout_seconds,
            ),
            "push tasks",
            REQUEST_ATTEMPTS,
        )
        _raise_for_status(response, "push tasks")
        body = dict(response.json())
        # `task_count` là thứ duy nhất caller/test quan tâm và là thứ duy nhất
        # cộng dồn được; các field khác của lô cuối giữ nguyên để không mất
        # thông tin chẩn đoán (vd `annotation_count`, `duration`).
        totals = {**body, "task_count": totals["task_count"] + int(body.get("task_count") or 0)}
    return totals


def get_project_status(config: LabelStudioConfig, project_id: int) -> dict[str, Any]:
    """GET /api/projects/<id>/ -> dict đầy đủ (task_number, finished_task_number,
    in_review_task_number, approved_task_number, rejected_task_number, ...).
    Tầng gọi tự rút field cần, giữ nguyên response ở đây để không phải cập
    nhật client mỗi khi UI cần thêm 1 field mới."""
    response = _send_with_retry(
        lambda: requests.get(
            f"{config.base_url}/api/projects/{project_id}/",
            headers=_auth_headers(config),
            timeout=config.timeout_seconds,
        ),
        "get project status",
        REQUEST_ATTEMPTS,
    )
    _raise_for_status(response, "get project status")
    return dict(response.json())


def is_project_complete(status: dict[str, Any]) -> bool:
    """True khi mọi task đã đủ annotation. `finished_task_number`/`task_number`
    None nghĩa là project rỗng hoặc endpoint chưa annotate với with_counts()
    — coi là chưa hoàn thành, không phải lỗi."""
    task_number = status.get("task_number")
    finished = status.get("finished_task_number")
    if not isinstance(task_number, int) or not isinstance(finished, int) or task_number == 0:
        return False
    return finished >= task_number


def export_coco(config: LabelStudioConfig, project_id: int, all_tasks: bool = False) -> bytes:
    """GET /api/projects/<id>/export?exportType=COCO -> raw response bytes.

    Đã test thật: response luôn là ZIP (chứa images/ rỗng + result.json) kể cả
    khi task không có ảnh tải kèm — download_resources không bật nên
    images/ trong zip luôn rỗng, chỉ result.json có nội dung. Tầng gọi tự mở
    zip lấy result.json (không làm ở đây để giữ module này không phụ thuộc
    `zipfile` cho một format có thể đổi theo phiên bản Label Studio).

    `all_tasks=False` (mặc định) là lựa chọn CÓ CHỦ ĐÍCH, không phải bỏ sót.
    So sánh trên chính deployment này với một project 3 task / 1 task đã gán:

      download_all_tasks=true  -> images: 3, annotations: 1
                                  (2 ảnh chưa gán có width/height = null)
      download_all_tasks=false -> images: 1, annotations: 1

    Sync là TĂNG DẦN — chạy lại nhiều lần trong lúc người ta còn đang gán —
    nên chỉ nên chốt phần đã thật sự có người đụng vào. Lấy cả task chưa gán
    nghĩa là mỗi annotation_set khai cả nghìn ảnh "có nhãn" mà thực ra rỗng,
    kèm width/height null trong file COCO lưu vĩnh viễn ở CAS.

    Xoá nhãn vẫn lan về Hub đúng: annotator xoá hết box rồi Submit sẽ để lại
    một annotation `result: []`, và ảnh đó VẪN nằm trong export (đã kiểm
    chứng) — merge COCO thấy ảnh ở file mới nên lấy theo file mới, tức là
    không còn box. Chỉ trường hợp xoá HẲN bản ghi annotation là không lan
    được, nhưng đó không phải thao tác trong luồng gán nhãn bình thường.
    """
    response = _send_with_retry(
        lambda: requests.get(
            f"{config.base_url}/api/projects/{project_id}/export",
            headers=_auth_headers(config),
            params={
                "exportType": "COCO",
                "download_all_tasks": "true" if all_tasks else "false",
            },
            timeout=config.timeout_seconds,
        ),
        "export coco",
        REQUEST_ATTEMPTS,
    )
    _raise_for_status(response, "export coco")
    return response.content


# Event Label Studio phát khi annotation đổi. Tên lấy từ
# label_studio/webhooks/models.py::WebhookAction — lưu ý số ít/số nhiều KHÔNG
# nhất quán ở upstream (ANNOTATION_CREATED nhưng ANNOTATIONS_DELETED); sai tên
# thì API trả 400 chứ không im lặng bỏ qua.
ANNOTATION_WEBHOOK_ACTIONS = (
    "ANNOTATION_CREATED",
    "ANNOTATIONS_CREATED",
    "ANNOTATION_UPDATED",
    "ANNOTATIONS_DELETED",
)


def create_webhook(
    config: LabelStudioConfig,
    project_id: int,
    url: str,
    headers: dict[str, str],
    actions: tuple[str, ...] = ANNOTATION_WEBHOOK_ACTIONS,
) -> int:
    """POST /api/webhooks/ -> webhook id.

    `url` PHẢI có hostname dạng tên miền có dấu chấm: trường `url` của model
    Webhook là Django URLField, và URLValidator từ chối hostname không có TLD.
    Đã gặp thật — `http://storage-api:8000/...` trả 400
    {"url": ["Enter a valid URL."]}, còn `http://storage-api.internal:8000/...`
    thì 201. Vì vậy compose.yaml đặt network alias `storage-api.internal` cho
    service storage-api; đừng đổi về tên service trần.
    """
    response = _send_with_retry(
        lambda: requests.post(
            f"{config.base_url}/api/webhooks/",
            headers=_auth_headers(config),
            json={
                "project": project_id,
                "url": url,
                "send_payload": True,
                "send_for_all_actions": False,
                "actions": list(actions),
                "headers": headers,
                "is_active": True,
            },
            timeout=config.timeout_seconds,
        ),
        "create webhook",
        REQUEST_ATTEMPTS,
    )
    _raise_for_status(response, "create webhook")
    webhook_id = response.json().get("id")
    if webhook_id is None:
        raise LabelStudioClientError(
            f"create webhook response missing id: body={response.text[:500]!r}"
        )
    return int(webhook_id)



def extract_content_sha256_from_coco_file_name(file_name: str) -> str | None:
    """`images/<8-hex>__<content_sha256 64-hex>` -> `<content_sha256>`.

    Trả None nếu file_name không khớp mẫu (task được push từ nơi khác, không
    qua push_tasks() — không phải lỗi, tầng gọi tự quyết định bỏ qua ảnh đó
    hay raise, tuỳ ngữ cảnh)."""
    match = COCO_FILE_NAME_PATTERN.match(file_name)
    if match is None:
        return None
    return match.group("content_sha256")


def delete_project(config: LabelStudioConfig, project_id: int) -> None:
    response = _send_with_retry(
        lambda: requests.delete(
            f"{config.base_url}/api/projects/{project_id}/",
            headers=_auth_headers(config),
            timeout=config.timeout_seconds,
        ),
        "delete project",
        REQUEST_ATTEMPTS,
    )
    # A previous retry may already have deleted the project before its response
    # was lost. Treating 404 as success makes the operation safely repeatable.
    if response.status_code not in (204, 404):
        _raise_for_status(response, "delete project")
