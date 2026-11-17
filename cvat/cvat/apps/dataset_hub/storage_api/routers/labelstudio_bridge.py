"""Cầu nối UI Dataset Hub <-> Label Studio (module gán nhãn tự deploy riêng).

Luồng mà router này phục vụ, từ đầu đến cuối:

    tạo dataset xong  ->  POST .../labelstudio/provision
                          (cắt bộ thành N project, đẩy task, gắn webhook)
    annotator bấm Submit trong Label Studio
                      ->  webhook POST /v1/labelstudio/webhook (chỉ ĐÁNH DẤU)
    tạo dataset version
                      ->  đồng bộ mọi project đã đổi đúng một lần
                      ->  freeze ảnh + annotation revisions thành một snapshot

Ảnh KHÔNG copy vào Label Studio: task trỏ tới route media proxy
(GET /v1/labelstudio/media/{content_sha256}) ở đây, route đó redirect (302)
sang presigned URL S3 CAS hiện có — sinh mới mỗi lần Label Studio load ảnh,
không phụ thuộc TTL cố định nhúng sẵn trong Task.data (annotator có thể mở
task sau nhiều giờ).

Nhãn KHÔNG nhân đôi: Label Studio là nơi làm việc tạm thời (annotate/review),
build_hub là nguồn sự thật duy nhất về version. Chỉ checkpoint tạo dataset
version mới được chốt annotation revisions về Hub.
"""

from __future__ import annotations

import hmac
import json
import logging
from datetime import UTC, datetime
from xml.etree import ElementTree
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, status
from storage_api.native_database import NativeDatabaseRoute
from fastapi.responses import RedirectResponse
from pydantic import JsonValue

from storage_api.coco_to_labelstudio import (
    CocoPreannotationError,
    CocoPreannotations,
    build_coco_preannotations,
    coco_references,
    parse_coco_documents,
)
from storage_api.deps import (
    Sha256Path,
    StorageContext,
    actor_name,
    context,
    require_owner,
)
from storage_api.errors import (
    AnnotationValidationError,
    ObjectMissingError,
    ObjectTooLargeError,
)
from storage_api.labelstudio_bridge import shard_title
from storage_api.labelstudio_client import (
    LabelStudioAuthError,
    LabelStudioClientError,
    create_project,
    create_webhook,
    get_project_status,
    is_project_complete,
)
from storage_api.labelstudio_client import (
    push_tasks as ls_push_tasks,
)
from storage_api.labelstudio_labelconfig import (
    UnsupportedTaskError,
    build_label_config,
    categories_from_coco,
)
from storage_api.labelstudio_sync import labelstudio_config
from storage_api.models import (
    LabelStudioProjectListResponse,
    LabelStudioProjectStatusResponse,
    LabelStudioProjectSummary,
    LabelStudioProvisionRequest,
    LabelStudioProvisionResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(route_class=NativeDatabaseRoute)

# Một lượt provision mở tối đa ngần này phần. Bộ 500k ảnh với capacity mặc
# định 10.000 là 50 project — tạo hết trong MỘT request HTTP nghĩa là giữ kết
# nối hàng chục phút và không có cách nào biết đã tới đâu nếu nó đứt. Thay vào
# đó trả về has_more_unassigned=true, UI gọi lại; mỗi lượt là một đơn vị công
# việc hoàn chỉnh (project đã tạo thì đã có task và webhook).
#
# Lưu ý khi đổi capacity: fetch_limit = capacity * MAX_SHARDS_PER_CALL + 1, tức
# một lượt nạp tối đa ngần đó content hash vào RAM. Với 10.000 x 20 = 200.001
# hash (32 byte mỗi cái) là ~6 MB — chấp nhận được. Nhân cả hai số lên nữa thì
# phải xem lại chỗ này trước.
MAX_SHARDS_PER_CALL = 20


def _handle_client_error(error: LabelStudioClientError) -> HTTPException:
    if isinstance(error, LabelStudioAuthError):
        logger.error("labelstudio refresh token rejected", extra={"error": str(error)})
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Label Studio service credential rejected — cần bootstrap lại tài khoản service",
        )
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error))


def _project_url(storage: StorageContext, project_id: int) -> str:
    """Link mở phần này trong trình duyệt. `labelstudio_public_url`, KHÔNG
    `labelstudio_url` (tên service nội bộ, trình duyệt không resolve được)."""
    return f"{storage.settings.labelstudio_public_url.rstrip('/')}/projects/{project_id}/data"


def _summary(storage: StorageContext, row: dict) -> LabelStudioProjectSummary:
    return LabelStudioProjectSummary(
        project_id=int(row["project_id"]),
        dataset_id=row["dataset_id"],
        task=str(row["task"]),
        shard_index=int(row["shard_index"]),
        title=str(row["title"]),
        url=_project_url(storage, int(row["project_id"])),
        asset_count=int(row.get("asset_count") or 0),
        created_by=str(row["created_by"]),
        created_at=row["created_at"],
        last_synced_at=row["last_synced_at"],
        sync_pending=row["sync_requested_at"] is not None,
        last_annotation_set_id=row["last_annotation_set_id"],
        annotation_version=row.get("annotation_version"),
        last_error=row["last_error"],
    )


# ── Mở không gian gán nhãn cho một bộ ───────────────────────────────────────
def _resolve_label_config(
    storage: StorageContext,
    dataset_id: UUID,
    body: LabelStudioProvisionRequest,
    existing_labels: list[str],
) -> str:
    """label_config do client truyền > sinh từ `labels` client khai > sinh từ
    `categories` của file COCO đang active trong bộ > nhãn mặc định.

    Bậc thứ ba là thứ làm cho "tạo bộ xong là gán nhãn được ngay" thành sự
    thật với bộ đã qua prelabel: lớp nhãn có sẵn trong file COCO mà pipeline
    sinh ra, không phải gõ lại."""
    if body.label_config:
        return body.label_config
    labels = list(body.labels or existing_labels)
    if not labels:
        labels = _labels_from_existing_annotations(storage, dataset_id, body.task)
    try:
        return build_label_config(body.task, labels)
    except UnsupportedTaskError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error


def _load_coco_preannotations(
    storage: StorageContext,
    dataset_id: UUID,
    task: str,
    target_content_hashes: list[bytes],
) -> CocoPreannotations:
    locations = storage.database.active_coco_annotation_set_locations(dataset_id, task)
    if not locations:
        return CocoPreannotations([], [], {}, 0)
    try:
        contents = [
            storage.s3.read_object(
                bucket,
                key,
                storage.settings.max_annotation_bytes,
                "MAX_ANNOTATION_BYTES",
            )
            for bucket, key in locations
        ]
        documents = parse_coco_documents(contents)
        references = coco_references(documents)
        resolved, ambiguous, _total = storage.database.resolve_asset_references(
            dataset_id, references
        )
        if ambiguous:
            raise CocoPreannotationError(
                "active COCO image names match multiple dataset assets: "
                f"examples={sorted(ambiguous)[:10]!r}"
            )
        target_content_sha256 = {value.hex() for value in target_content_hashes}
        content_hashes = sorted(target_content_sha256.intersection(resolved.values()))
        dimensions = storage.database.image_dimensions(
            [bytes.fromhex(value) for value in content_hashes]
        )
        return build_coco_preannotations(
            documents,
            resolved,
            dimensions,
            task,
            target_content_sha256,
        )
    except (ObjectMissingError, ObjectTooLargeError, json.JSONDecodeError) as error:
        raise CocoPreannotationError(
            f"could not read active COCO annotations for Label Studio: {error}"
        ) from error


def _validate_preannotation_label_config(
    label_config: str,
    task: str,
    categories: list[str],
    region_count: int,
) -> None:
    if region_count == 0:
        return
    control_tag = {
        "object-detection": "RectangleLabels",
        "zero-shot-object-detection": "RectangleLabels",
        "image-segmentation": "PolygonLabels",
    }.get(task)
    if control_tag is None:
        raise CocoPreannotationError(
            f"COCO pre-annotations are not supported for Label Studio task {task!r}"
        )
    try:
        root = ElementTree.fromstring(label_config)
    except ElementTree.ParseError as error:
        raise CocoPreannotationError(
            f"Label Studio label_config is invalid XML: {error}"
        ) from error
    control = next(
        (
            element
            for element in root.iter(control_tag)
            if element.get("name") == "label" and element.get("toName") == "image"
        ),
        None,
    )
    if control is None:
        raise CocoPreannotationError(
            f"label_config must contain <{control_tag} name=\"label\" toName=\"image\"> "
            "to import existing COCO annotations"
        )
    configured_labels = {
        value
        for child in control
        if child.tag == "Label" and (value := child.get("value")) is not None
    }
    missing = [category for category in categories if category not in configured_labels]
    if missing:
        raise CocoPreannotationError(
            "label_config does not define categories used by active COCO annotations: "
            f"missing={missing!r}"
        )


def _labels_from_existing_annotations(
    storage: StorageContext, dataset_id: UUID, task: str
) -> list[str]:
    location = storage.database.latest_coco_annotation_set_location(dataset_id, task)
    if location is None:
        return []
    bucket, key = location
    try:
        content = storage.s3.read_object(
            bucket, key, storage.settings.max_annotation_bytes, "MAX_ANNOTATION_BYTES"
        )
        return categories_from_coco(json.loads(content))
    except (ObjectMissingError, ObjectTooLargeError, json.JSONDecodeError) as error:
        # Gợi ý nhãn hỏng thì rơi về mặc định — không đáng để chặn cả việc mở
        # project chỉ vì không đọc được một file để tham khảo.
        logger.warning(
            "labelstudio provision: không đọc được nhãn sẵn có để gợi ý lớp nhãn",
            extra={"dataset_id": str(dataset_id), "task": task, "error": str(error)},
        )
        return []


def _push_chunk(
    storage: StorageContext,
    project_id: int,
    content_hashes: list[bytes],
    preannotations: CocoPreannotations,
) -> int:
    """Đẩy task rồi MỚI ghi nhận đã giao ảnh cho project.

    Thứ tự này quan trọng: đẩy hỏng thì không có gì được ghi, lần provision sau
    coi những ảnh đó là chưa giao và thử lại. Ghi trước rồi đẩy hỏng thì ảnh bị
    đánh dấu "đã giao" mà không có task nào — im lặng biến mất khỏi việc gán
    nhãn, không ai phát hiện ra.
    """
    # URL TUYỆT ĐỐI trỏ về chính origin của Label Studio, KHÔNG về storage-api.
    #
    # Vì sao không phải storage-api: `Task.data.image` được frontend gán thẳng
    # vào `img.src`, nên bên tải ảnh là TRÌNH DUYỆT của annotator, không phải
    # server Label Studio. `http://storage-api:8000/...` không trình duyệt nào
    # resolve được (đã kiểm bằng `getent hosts`: rỗng), còn
    # `http://127.0.0.1:8001/...` thì với annotator ở máy khác lại trỏ về máy
    # CỦA HỌ (đã gặp thật: client 10.0.1.196 mở UI, ảnh không hiện). Trỏ về
    # Label Studio nghĩa là chỉ cần MỘT cổng mở ra mạng — storage-api giữ
    # nguyên 127.0.0.1, xem labelstudio/label_studio/core/dataset_hub.py.
    #
    # Đường dẫn TƯƠNG ĐỐI, không ghi host vào task. Deployment thật đi qua một
    # reverse proxy HTTPS có hostname sinh tạm (p8085-....apps.uavx.vts-ai.space)
    # — ghi host đó vào Task.data nghĩa là mỗi lần proxy đổi tên là toàn bộ task
    # cũ trỏ vào hư không, phải provision lại cả bộ. Đường dẫn tương đối phân
    # giải theo đúng origin annotator đang mở, nên sống qua mọi lần đổi.
    #
    # Từng thử ghi URL tuyệt đối (LABELSTUDIO_PUBLIC_URL) và đã xác nhận KHÔNG
    # phải cách sửa: với cả hai dạng, log Label Studio cho thấy trình duyệt
    # không hề gửi request nào tới /dh-media/ — grid dừng trước đó, nên hình
    # dạng URL không phải nguyên nhân.
    tasks: list[dict[str, JsonValue]] = []
    region_count = 0
    for content_hash in content_hashes:
        content_hex = content_hash.hex()
        task_payload: dict[str, JsonValue] = {
            "data": {"image": f"/dh-media/{content_hex}"}
        }
        results = preannotations.results_by_content_sha256.get(content_hex, [])
        if results:
            task_payload["predictions"] = [
                {"model_version": "dataset-hub-active-coco", "result": results}
            ]
            region_count += len(results)
        tasks.append(task_payload)
    ls_push_tasks(labelstudio_config(storage.settings), project_id, tasks)
    storage.database.assign_labelstudio_project_assets(project_id, content_hashes)
    return region_count


def _ensure_webhook(storage: StorageContext, project_id: int) -> None:
    """Đăng ký webhook ANNOTATION_* cho project, nếu chưa có.

    Provision can still finish if registration fails because the project and
    its tasks are usable. The error remains visible and dataset-version
    checkpoints fail explicitly until provisioning repairs the webhook.
    """
    try:
        webhook_id = create_webhook(
            labelstudio_config(storage.settings),
            project_id,
            f"{storage.settings.storage_api_internal_url.rstrip('/')}/v1/labelstudio/webhook",
            {"X-Labelstudio-Webhook-Secret": storage.settings.labelstudio_webhook_secret},
        )
    except LabelStudioClientError as error:
        logger.warning(
            "labelstudio provision: không đăng ký được webhook",
            extra={"project_id": project_id, "error": str(error)},
        )
        storage.database.set_labelstudio_project_error(
            project_id, f"không đăng ký được webhook theo dõi thay đổi nhãn: {error}"
        )
        return
    storage.database.set_labelstudio_project_webhook(project_id, webhook_id)


@router.post(
    "/v1/datasets/{dataset_id}/labelstudio/provision",
    response_model=LabelStudioProvisionResponse,
    status_code=status.HTTP_201_CREATED,
)
def provision_labelstudio(
    dataset_id: UUID, body: LabelStudioProvisionRequest, request: Request
) -> LabelStudioProvisionResponse:
    """Mở/mở rộng không gian gán nhãn cho một bộ dữ liệu.

    IDEMPOTENT theo ảnh: chỉ ảnh CHƯA thuộc project nào của (dataset, task) mới
    được đẩy đi (bảng labelstudio_project_assets). Gọi lại sau khi bộ có thêm
    ảnh sẽ đổ tiếp vào phần đang dở rồi mới mở phần mới — gọi lại khi không có
    ảnh mới thì không tạo gì, chỉ trả về hiện trạng.
    """
    storage = context(request)
    dataset_row = require_owner(storage, request, dataset_id)
    created_by = actor_name(request)

    # Kiểm task hợp lệ TRƯỚC khi tạo bất cứ thứ gì bên Label Studio: sai task
    # thì INSERT sẽ vỡ FK và để lại project mồ côi bên kia không ai dọn.
    try:
        storage.database.assert_task_accepts_format(body.task, "coco")
    except AnnotationValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error

    capacity = body.max_tasks_per_project or storage.settings.labelstudio_max_tasks_per_project

    # Vá webhook cho project đã tạo từ trước khi có cơ chế này (hoặc lần trước
    # đăng ký hỏng) — provision cũng là đường sửa chữa, không chỉ đường tạo.
    for row in storage.database.list_labelstudio_projects(dataset_id, body.task):
        if row["webhook_id"] is None:
            _ensure_webhook(storage, int(row["project_id"]))

    fetch_limit = capacity * MAX_SHARDS_PER_CALL + 1
    pending = storage.database.labelstudio_unassigned_image_hashes(
        dataset_id, body.task, fetch_limit
    )
    has_more = len(pending) > capacity * MAX_SHARDS_PER_CALL
    pending = pending[: capacity * MAX_SHARDS_PER_CALL]

    pushed = 0
    pushed_preannotations = 0
    created = 0
    try:
        preannotations = (
            _load_coco_preannotations(storage, dataset_id, body.task, pending)
            if pending
            else CocoPreannotations([], [], {}, 0)
        )
        label_config = (
            _resolve_label_config(
                storage, dataset_id, body, preannotations.categories
            )
            if pending
            else ""
        )
        _validate_preannotation_label_config(
            label_config,
            body.task,
            preannotations.used_categories,
            preannotations.region_count,
        )
    except CocoPreannotationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"cannot import existing COCO annotations into Label Studio: {error}",
        ) from error

    try:
        # 1) Đổ tiếp vào phần cuối còn chỗ, trước khi mở phần mới.
        shard = storage.database.labelstudio_open_shard(dataset_id, body.task)
        if pending and shard is not None and int(shard["asset_count"]) < capacity:
            room = capacity - int(shard["asset_count"])
            chunk, pending = pending[:room], pending[room:]
            pushed_preannotations += _push_chunk(
                storage, int(shard["project_id"]), chunk, preannotations
            )
            pushed += len(chunk)

        # 2) Create additional shards after filling the last existing shard.
        while pending:
            chunk, pending = pending[:capacity], pending[capacity:]
            shard_index = storage.database.labelstudio_next_shard_index(dataset_id, body.task)
            title = shard_title(str(dataset_row["slug"]), body.task, shard_index)
            project_id = create_project(labelstudio_config(storage.settings), title, label_config)
            storage.database.create_labelstudio_project(
                project_id, dataset_id, body.task, created_by, shard_index, title
            )
            _ensure_webhook(storage, project_id)
            pushed_preannotations += _push_chunk(
                storage, project_id, chunk, preannotations
            )
            created += 1
            pushed += len(chunk)
    except LabelStudioClientError as error:
        # Không rollback: project đã tạo xong ở vòng trước là công việc thật,
        # có task thật, gán nhãn được. Phần chưa đẩy vẫn nằm trong
        # "chưa giao cho ai" nên gọi lại provision là tiếp tục đúng chỗ dở.
        # KHÔNG dùng key "created" trong extra: logging.LogRecord đã có thuộc
        # tính `created` (timestamp) và makeRecord raise KeyError khi bị ghi
        # đè — biến một lỗi 502 có thông điệp rõ ràng thành 500 vô nghĩa.
        logger.warning(
            "labelstudio provision dừng giữa chừng",
            extra={
                "dataset_id": str(dataset_id),
                "created_project_count": created,
                "error": str(error),
            },
        )
        raise _handle_client_error(error) from error

    rows = storage.database.list_labelstudio_projects(dataset_id, body.task)
    return LabelStudioProvisionResponse(
        dataset_id=dataset_id,
        task=body.task,
        projects=[_summary(storage, row) for row in rows],
        created_project_count=created,
        pushed_asset_count=pushed,
        pushed_preannotation_count=pushed_preannotations,
        has_more_unassigned=has_more,
    )


@router.get(
    "/v1/datasets/{dataset_id}/labelstudio/projects",
    response_model=LabelStudioProjectListResponse,
)
def list_labelstudio_projects(
    dataset_id: UUID, request: Request, task: str | None = None
) -> LabelStudioProjectListResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    rows = storage.database.list_labelstudio_projects(dataset_id, task)
    return LabelStudioProjectListResponse(
        projects=[_summary(storage, row) for row in rows]
    )


# ── Một project cụ thể ──────────────────────────────────────────────────────
def _require_project(storage: StorageContext, request: Request, project_id: int, min_role="editor") -> dict:
    row = storage.database.labelstudio_project(project_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"unknown labelstudio project_id={project_id!r}",
        )
    # Quyền kiểm trên dataset mà project THẬT SỰ thuộc về (đọc từ bảng), không
    # phải dataset client khai — client khai được thì người có quyền trên bộ A
    # sync được nhãn của project thuộc bộ B vào A.
    require_owner(storage, request, row["dataset_id"], min_role=min_role)
    return row


@router.get(
    "/v1/labelstudio/projects/{project_id}/status",
    response_model=LabelStudioProjectStatusResponse,
)
def get_labelstudio_project_status(
    project_id: int, request: Request
) -> LabelStudioProjectStatusResponse:
    storage = context(request)
    _require_project(storage, request, project_id, min_role="viewer")
    try:
        raw_status = get_project_status(labelstudio_config(storage.settings), project_id)
    except LabelStudioClientError as error:
        raise _handle_client_error(error) from error
    return LabelStudioProjectStatusResponse(
        project_id=project_id,
        task_number=raw_status.get("task_number") or 0,
        finished_task_number=raw_status.get("finished_task_number") or 0,
        in_review_task_number=raw_status.get("in_review_task_number"),
        approved_task_number=raw_status.get("approved_task_number"),
        rejected_task_number=raw_status.get("rejected_task_number"),
        is_complete=is_project_complete(raw_status),
    )


@router.get("/v1/labelstudio/media/{content_sha256}", response_class=RedirectResponse)
def get_labelstudio_media(content_sha256: Sha256Path, request: Request) -> RedirectResponse:
    """Proxy redirect cho Task.data.image — KHÔNG kiểm quyền per-user: caller
    thật sự là Label Studio (server-to-server, tải ảnh để hiển thị trong
    Editor), không phải trình duyệt của 1 user cụ thể có X-API-Key. An toàn vì
    content_sha256 không đoán được (không liệt kê được danh sách), và route
    này chỉ redirect sang presigned GET — không sửa/xoá gì."""
    storage = context(request)
    row = storage.database.blob(bytes.fromhex(content_sha256))
    if row is None or row.kind != "image":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"image does not exist: content_sha256={content_sha256!r}",
        )
    return RedirectResponse(
        url=storage.s3.presign_get(row.s3_bucket, row.s3_key),
        status_code=status.HTTP_302_FOUND,
    )


@router.post("/v1/labelstudio/webhook", include_in_schema=False)
async def labelstudio_webhook(
    request: Request,
    x_labelstudio_webhook_secret: str = Header(default=""),
) -> dict[str, str]:
    """Nhận ANNOTATION_CREATED/UPDATED/ANNOTATIONS_CREATED/DELETED và chỉ ĐÁNH
    DẤU project là "có thay đổi".

    Handler này PHẢI nhanh. Webhook của Label Studio chạy đồng bộ ngay trong
    request lưu annotation (webhooks/utils.py::run_webhook ->
    start_job_async_or_sync, và compose này không có Redis nên rơi về nhánh
    sync) — mọi mili-giây ở đây là mili-giây annotator ngồi chờ nút Submit.
    Export COCO + ghi S3 + commit chỉ chạy khi người dùng tạo dataset version.

    Route này nằm trong PUBLIC_PATH_PREFIXES (không qua middleware
    X-API-Key/X-Service-Key thông thường — Label Studio không biết gửi 2 header
    đó) — tự verify bằng shared-secret riêng (LABELSTUDIO_WEBHOOK_SECRET, khác
    INTERNAL_SERVICE_KEY có chủ đích, xem settings.py).
    """
    storage = context(request)
    if not hmac.compare_digest(
        x_labelstudio_webhook_secret, storage.settings.labelstudio_webhook_secret
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid webhook secret"
        )

    payload = await request.json()
    project = payload.get("project")
    project_id = project.get("id") if isinstance(project, dict) else None
    if not isinstance(project_id, int):
        return {"status": "ignored", "reason": "no project id in payload"}

    if storage.database.labelstudio_project_dataset_id(project_id) is None:
        return {"status": "ignored", "reason": f"unknown project_id={project_id!r}"}

    storage.database.request_labelstudio_sync(project_id, datetime.now(UTC))
    return {"status": "dirty"}
