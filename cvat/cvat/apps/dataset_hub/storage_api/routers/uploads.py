from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, status
from storage_api.native_database import NativeDatabaseRoute
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from storage_api.archive import ArchiveError, expand_zip
from storage_api.audio_probe import is_audio_name
from storage_api.deps import context, require_owner
from storage_api.errors import TooManyUploadsError
from storage_api.models import (
    HealthResponse,
    LandingTarget,
    PresignBatchRequest,
    PresignBatchResponse,
)
from storage_api.s3 import landing_key

router = APIRouter(route_class=NativeDatabaseRoute)


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    storage = context(request)
    storage.database.check()
    storage.s3.check()
    return HealthResponse(status="ok")


# ── T0 ─────────────────────────────────────────────────────────────────────────
@router.post("/v1/annotations/presign", response_model=PresignBatchResponse)
@router.post("/v1/uploads/presign", response_model=PresignBatchResponse)
def presign_batch(body: PresignBatchRequest, request: Request) -> PresignBatchResponse:
    """Chỗ đổ byte vào landing. Client không cần hash, không cần biết media type."""
    storage = context(request)
    require_owner(storage, request, body.dataset_id)
    moment = datetime.now(UTC)
    targets: list[LandingTarget] = []
    for item in body.items:
        key = landing_key(
            storage.s3.raw_root, body.source_system, item.original_name, moment, uuid4().hex
        )
        targets.append(
            LandingTarget(
                landing_key=key,
                original_name=item.original_name,
                url=storage.s3.presign_landing_put(key),
                headers={},
            )
        )
    return PresignBatchResponse(
        bucket=storage.s3.bucket,
        expires_in_seconds=storage.settings.presigned_url_ttl_seconds,
        items=targets,
    )


@router.post("/v1/uploads/direct", response_model=PresignBatchResponse)
async def upload_direct(request: Request) -> PresignBatchResponse:
    """Đổ byte vào landing qua chính API này thay vì để trình duyệt PUT thẳng S3.

    Vì sao không presign cho trình duyệt: PUT cross-origin đòi CORS trên bucket,
    mà `vtsai-datalake` dùng chung với hệ khác và `PutBucketCors` ghi đè toàn bộ
    cấu hình CORS của bucket — cùng loại rủi ro đã tránh ở lifecycle. Đường
    presign vẫn còn nguyên cho CLI (`scripts/upload_dataset.py`), nơi không có
    trình duyệt nên không có CORS. Byte đi qua tiến trình này nên đường này chỉ
    hợp cho upload cỡ UI; nạp hàng loạt vẫn dùng CLI.

    Không dùng `Form()`/`File()` injection của FastAPI ở đây: Starlette parse
    multipart với `max_files=1000` CỨNG (không expose qua decorator), nên nếu
    khai theo kiểu đó thì MAX_DIRECT_UPLOAD_FILES > 1000 không bao giờ có tác
    dụng — request đã bị Starlette chặn ở tầng parse form trước khi hàm này
    chạy. Tự gọi request.form(max_files=...) để ngưỡng cấu hình được là
    ngưỡng thật sự áp dụng.

    File .pdf KHÔNG được tách trang ở đây, khác .zip (`expand_archives`) —
    một entry zip đã LÀ byte ảnh sẵn, còn một trang PDF chỉ trở thành ảnh sau
    khi được render, việc đó cần server mở lại toàn bộ file. PDF land nguyên
    vẹn qua đường này (rơi vào nhánh else bên dưới), UI gọi tiếp
    `POST /v1/ingest/pdf-split` với `landing_key` trả về để tách trang.
    """
    storage = context(request)
    max_files = storage.settings.max_direct_upload_files
    try:
        form = await request.form(max_files=max_files, max_fields=16)
    except StarletteHTTPException as error:
        # Request.form() tự bắt MultiPartException (quá nhiều file/field) và
        # raise lại thành starlette.exceptions.HTTPException(400) TRƯỚC khi
        # nó lộ ra ngoài — bắt MultiPartException trực tiếp ở đây sẽ không bao
        # giờ chạm tới. Đổi 400 chung chung thành 413 đúng ngữ nghĩa.
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"request rejected while parsing multipart form: {error.detail}. "
                "Dùng scripts/upload_dataset.py (CLI) cho batch lớn."
            ),
        ) from error

    try:
        dataset_id = UUID(str(form["dataset_id"]))
        source_system = str(form["source_system"])
    except (KeyError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"missing or invalid form field: {error}",
        ) from error
    expand_archives = str(form.get("expand_archives", "false")).lower() == "true"
    # request.form() (gọi thẳng Starlette, không qua FastAPI dependency
    # injection) trả starlette.datastructures.UploadFile, KHÔNG phải
    # fastapi.UploadFile — dù cái sau là subclass của cái trước. isinstance()
    # phải kiểm theo type gốc Starlette, nếu không filter này luôn rỗng.
    files = [item for item in form.getlist("files") if isinstance(item, StarletteUploadFile)]

    # require_owner, KHÔNG phải "dataset này có tồn tại không": route này chỉ
    # nhận X-API-Key (không nằm trong SERVICE_PATH_PREFIXES) nên caller luôn là
    # một user thật, và kiểm mỗi sự tồn tại nghĩa là BẤT KỲ user nào cũng đổ
    # được byte vào vùng landing dưới dataset_id của người khác. Byte đó chưa
    # vào bộ (phải qua /v1/ingest/commit, nơi đã có require_owner) và landing
    # tự hết hạn 30 ngày, nhưng đó là một đường ghi vào S3 không ai uỷ quyền.
    #
    # Kiểm SAU khi parse form là bắt buộc, không phải sơ suất: dataset_id là
    # một field CỦA form, chưa parse thì chưa biết caller nhắm vào bộ nào.
    require_owner(storage, request, dataset_id)
    moment = datetime.now(UTC)
    limit = storage.settings.max_image_bytes

    # Chặn quá tải khi nhiều dataset upload cùng lúc: tổng số request đang
    # trong hàm này (mọi worker process cộng lại) không được vượt
    # MAX_CONCURRENT_UPLOADS. Vượt ngưỡng -> 429, client tự retry thay vì xếp
    # hàng trong request (tránh chiếm thread pool vô thời hạn).
    slot_id = uuid4()
    try:
        storage.database.acquire_upload_slot(slot_id, storage.settings.max_concurrent_uploads)
    except TooManyUploadsError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
            headers={"Retry-After": "5"},
        ) from error

    try:
        # Đọc byte từ request stream PHẢI tuần tự (UploadFile.read() chia sẻ
        # chung một stream), nhưng ghi lên S3 thì mỗi file độc lập — tách hai
        # việc để chạy PUT song song thay vì đợi từng file một như trước.
        entries: list[tuple[str, bytes, str]] = []
        total_bytes = 0
        max_total_bytes = storage.settings.max_direct_upload_bytes

        def check_total_budget(added: int, context_name: str) -> None:
            nonlocal total_bytes
            total_bytes += added
            if total_bytes > max_total_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=(
                        "tổng dung lượng request /v1/uploads/direct vượt giới hạn: "
                        f"stopped_at={context_name!r}, total_bytes={total_bytes}, "
                        f"limit={max_total_bytes}. Dùng scripts/upload_dataset.py (CLI) "
                        "cho batch lớn."
                    ),
                )

        for upload in files:
            name = upload.filename or "unnamed"
            content = await upload.read()
            check_total_budget(len(content), name)
            if expand_archives and name.lower().endswith(".zip"):
                try:
                    for entry_name, entry_bytes in expand_zip(content, limit):
                        # Byte giải nén CỘNG THÊM vào ngân sách — zip nén tốt
                        # có thể nhỏ nhưng bung ra rất lớn, đây là nơi RAM thực
                        # sự bị tốn, không phải kích thước file zip ban đầu.
                        check_total_budget(len(entry_bytes), entry_name)
                        entries.append((entry_name, entry_bytes, "application/octet-stream"))
                except ArchiveError as error:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail=f"archive_name={name!r}: {error}",
                    ) from error
                continue
            entries.append((name, content, upload.content_type or "application/octet-stream"))

        for name, content, _media_type in entries:
            # PDF chưa tách trang nên chưa qua giới hạn max_image_bytes —
            # nó land nguyên file, chỉ trở thành ảnh sau khi /v1/ingest/pdf-split
            # render từng trang (xem storage_api/pdf_split.py). Giới hạn theo
            # đuôi file, không theo content-type (trình duyệt có thể gửi sai).
            if name.lower().endswith(".pdf"):
                file_limit = storage.settings.max_pdf_bytes
            elif is_audio_name(name):
                file_limit = storage.settings.max_audio_bytes
            else:
                file_limit = limit
            if len(content) > file_limit:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=(
                        f"file exceeds the configured limit: original_name={name!r}, "
                        f"size_bytes={len(content)}, limit={file_limit}"
                    ),
                )

        def land(entry: tuple[str, bytes, str]) -> LandingTarget:
            name, content, media_type = entry
            key = landing_key(storage.s3.raw_root, source_system, name, moment, uuid4().hex)
            storage.s3.put_landing(key, content, media_type)
            return LandingTarget(landing_key=key, original_name=name, url="", headers={})

        if not entries:
            targets: list[LandingTarget] = []
        elif len(entries) == 1:
            targets = [land(entries[0])]
        else:
            workers = min(storage.settings.ingest_workers, len(entries))
            with ThreadPoolExecutor(
                max_workers=workers, thread_name_prefix="landing-put"
            ) as executor:
                targets = list(executor.map(land, entries))
    finally:
        storage.database.release_upload_slot(slot_id)

    return PresignBatchResponse(
        bucket=storage.s3.bucket,
        expires_in_seconds=0,
        items=targets,
    )
