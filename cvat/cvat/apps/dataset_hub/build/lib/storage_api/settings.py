import dataclasses
import os

from pydantic import BaseModel, ConfigDict, Field

from storage_api.prelabel_coco import DEFAULT_PRELABEL_SCHEMA, PrelabelResponseSchema


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    database_url: str
    database_pool_min_size: int = Field(gt=0)
    database_pool_max_size: int = Field(gt=0)
    # Để trống hai endpoint khi chạy trên AWS S3 thật: boto3 tự dùng endpoint theo region.
    s3_internal_endpoint: str | None
    s3_public_endpoint: str | None
    s3_access_key_id: str
    s3_secret_access_key: str
    s3_region: str
    s3_addressing_style: str = Field(pattern=r"^(path|virtual|auto)$")
    # Một bucket duy nhất — có thể là bucket dùng chung với hệ khác (Viettel:
    # vtsai-datalake). S3_KEY_PREFIX chia raw/blobs/curated bằng prefix thay vì
    # bucket khi không có quyền/không cần tách bucket riêng. Để "" nếu có bucket
    # riêng cho Dataset Hub.
    s3_bucket: str
    s3_key_prefix: str
    presigned_url_ttl_seconds: int = Field(gt=0, le=3600)
    ingest_workers: int = Field(gt=0, le=128)
    max_image_bytes: int = Field(gt=0)
    max_annotation_bytes: int = Field(gt=0)
    # File PDF land nguyên vẹn rồi mở lại toàn bộ vào RAM để render từng
    # trang (pdf_split.py) — không range-read được như Parquet vì PDFium cần
    # cấu trúc random-access của cả file, không chỉ 1 row group.
    max_pdf_bytes: int = Field(gt=0)
    # Số dải byte tải song song cho một file lớn. 4 là con số đo được: CDN
    # bóp băng thông THEO TỪNG KẾT NỐI, nên 4 luồng cho ~4,4× thông lượng so
    # với 1 (2,3 -> 10,1 MB/s trên ModelScope). Cao hơn nữa là đẩy tải sang
    # hệ của người khác để đổi lấy phần lợi ngày càng nhỏ, và bộ nhớ đỉnh
    # tăng tuyến tính (workers × part size).
    large_file_workers: int = Field(gt=0, le=16, default=4)
    # Giới hạn TỔNG số request /v1/uploads/direct đang chạy CÙNG LÚC trên toàn
    # bộ server (mọi worker process cộng lại) — không phải giới hạn theo
    # dataset. API chạy nhiều uvicorn worker (process riêng), nên đếm phải nằm
    # ở Postgres chứ semaphore trong process không chia sẻ được giữa các worker.
    max_concurrent_uploads: int = Field(gt=0, le=1000)
    # Giới hạn MỘT request /v1/uploads/direct — đường này đọc byte qua chính
    # process API (không streaming ra S3 qua presigned URL như CLI), nên chỉ
    # hợp cho upload cỡ UI. Vượt ngưỡng thì bắt dùng CLI (scripts/upload_dataset.py)
    # thay vì server tự "chia nhỏ" một request đã trót nhận — tới lúc nhận
    # được thì RAM đã bị tốn rồi, chia lúc đó là quá muộn.
    max_direct_upload_files: int = Field(gt=0)
    max_direct_upload_bytes: int = Field(gt=0)

    # IDP-Prelabel-Pipeline: service OCR+layout riêng, gọi qua HTTP để chạy
    # "full prelabel" hàng loạt trên ảnh của 1 dataset. Base URL gồm cả
    # API_PREFIX của service đó (vd http://idp-prelabel-api:8000/api/v1).
    idp_prelabel_url: str
    prelabel_concurrency: int = Field(gt=0, le=16)
    prelabel_poll_interval_seconds: float = Field(gt=0)
    prelabel_submit_timeout_seconds: float = Field(gt=0)
    # 1 ảnh không xong trong khoảng này -> coi là lỗi, item được retry.
    prelabel_session_timeout_seconds: float = Field(gt=0)
    # Hình dạng JSON của response prelabel — mặc định khớp IDP-Prelabel-Pipeline.
    # Đổi provider khác (schema JSON khác) chỉ cần đổi PRELABEL_RESPONSE_* trong
    # .env, không sửa code. Xem prelabel_coco.py::PrelabelResponseSchema.
    prelabel_schema: PrelabelResponseSchema = DEFAULT_PRELABEL_SCHEMA

    # PII scan (SEC-07): vision LLM OpenAI-chat-completions-compatible, quét
    # từng ảnh phát hiện PII (mặt người, giấy tờ, biển số...). Không có bảng
    # config riêng trong DB như prelabel_config — phạm vi tính năng này chỉ
    # cần chạy được, không cần đổi provider qua UI không restart; token là
    # secret nên luôn từ env, không rớt vào DB dù có bảng config hay không.
    pii_scan_model_url: str
    pii_scan_model_token: str = Field(min_length=1)
    pii_scan_model_name: str = "/models"
    pii_scan_concurrency: int = Field(default=6, gt=0, le=16)
    pii_scan_timeout_seconds: float = Field(default=60.0, gt=0)
    # Siết theo hướng giảm false positive: has_pii=true CHỈ khi thông tin đọc
    # được/nhận diện được RÕ RÀNG thật, không suy diễn từ ảnh mờ/nhỏ/che khuất
    # hay dữ liệu mock/demo — người review phải tin được has_pii=true là PII
    # thật mà không cần tự mở lại từng ảnh để xác minh.
    pii_scan_prompt: str = (
        "Bạn là hệ thống kiểm duyệt dữ liệu, nhiệm vụ DUY NHẤT là xác định ảnh này có "
        "chứa PII (thông tin định danh cá nhân) THẬT SỰ RÕ RÀNG hay không.\n\n"
        "CHỈ đánh giá has_pii=true khi ảnh chứa ít nhất một trong các mục sau, VÀ "
        "mục đó ĐỌC ĐƯỢC RÕ RÀNG bằng mắt thường (không suy đoán, không phỏng "
        "đoán từ chi tiết mờ/nhỏ/bị che/bị cắt):\n"
        "- face: khuôn mặt người thật rõ nét, đủ để nhận diện danh tính (không tính "
        "hình vẽ, avatar hoạt hình, mannequin, hoặc mặt quá nhỏ/mờ/bị che/quay lưng)\n"
        "- id_document: CMND/CCCD/hộ chiếu/bằng lái — nhìn rõ đây là giấy tờ tuỳ thân\n"
        "- signature: chữ ký tay thật (không tính chữ in/font chữ)\n"
        "- license_plate: biển số xe đọc rõ được đầy đủ ký tự\n"
        "- contact_info: số điện thoại, email, hoặc địa chỉ nhà CỤ THỂ đọc được rõ "
        "ràng, gắn với MỘT người/hộ gia đình cụ thể (không tính địa chỉ công ty/"
        "cơ quan chung chung, hotline tổng đài, email dạng info@/support@)\n"
        "- financial_document: số thẻ ngân hàng, số tài khoản, hồ sơ bệnh án có tên "
        "bệnh nhân đọc được\n\n"
        "KHÔNG đánh giá has_pii=true chỉ vì: có VĂN BẢN/CHỮ nói chung mà không rõ nội "
        "dung; ảnh là biểu mẫu/template RỖNG không có dữ liệu điền vào; watermark; "
        "logo công ty; địa danh/toà nhà; hoặc bạn CHỈ NGHI NGỜ có thể có PII nhưng "
        "không đọc/thấy rõ được. Khi không chắc chắn, LUÔN chọn has_pii=false.\n\n"
        "Trả lời DUY NHẤT một JSON object theo đúng format sau, không thêm giải "
        "thích ngoài JSON:\n"
        '{"has_pii": true/false, "categories": ["face","id_document","signature",'
        '"license_plate","contact_info","financial_document"], '
        '"reason": "mô tả ngắn gọn bằng tiếng Việt, nêu rõ cái gì đọc được và ở đâu trong ảnh"}'
    )

    # Secret DÙNG CHUNG cho caller nội bộ (NiFi, script vận hành) — không phải
    # per-user: các route này (claim work, commit ingest, presign) đại diện
    # một tiến trình tin cậy trong mạng nội bộ, không đại diện một người dùng
    # cụ thể, nên không cần bảng service_accounts riêng cho một lớp caller.
    # Xem storage_api/app.py::authenticate (middleware).
    internal_service_key: str = Field(min_length=16)

    # Label Studio (module gán nhãn tự deploy, xem compose.yaml service
    # `labelstudio`). refresh_token là JWT của 1 tài khoản service, tạo 1 lần
    # lúc bootstrap (scripts/bootstrap_keycloak.py) — gần như vô hạn (đã xác
    # nhận bằng test thật: exp ~ năm 2226), storage-api tự đổi lấy access
    # token mới trước MỖI lần gọi (xem labelstudio_client.get_access_token).
    labelstudio_url: str
    labelstudio_refresh_token: str = Field(min_length=1)
    # URL mà container `labelstudio` dùng để gọi NGƯỢC lại storage-api (media
    # proxy) — KHÁC labelstudio_url (chiều storage-api -> labelstudio) và
    # KHÁC request.base_url (chiều UI -> storage-api, thường là
    # 127.0.0.1:8001, không resolve được từ trong container khác). Xem
    # routers/labelstudio_bridge.py::push_tasks.
    storage_api_internal_url: str
    # Shared-secret header cho webhook Label Studio -> storage-api (không
    # phải INTERNAL_SERVICE_KEY: webhook không đi qua middleware
    # authenticate() thông thường, xem routers/labelstudio_bridge.py).
    labelstudio_webhook_secret: str = Field(min_length=16)
    # URL TRÌNH DUYỆT của Label Studio — khác labelstudio_url (tên service nội
    # bộ, chỉ resolve được giữa các container). UI Dataset Hub dựng link "mở
    # phần này để gán nhãn" bằng giá trị này.
    labelstudio_public_url: str
    # Số ảnh tối đa mỗi project. Dataset lớn bị cắt thành nhiều phần: Label
    # Studio mở một project vài chục nghìn task thì grid/filter chậm thấy rõ,
    # và chia nhỏ cho nhiều annotator làm song song không giẫm chân nhau. Mỗi
    # phần có chuỗi version nhãn RIÊNG trong build_hub (original_name khác
    # nhau) — xem routers/labelstudio_bridge.py.
    labelstudio_max_tasks_per_project: int = Field(gt=0)


def require_environment(name: str) -> str:
    value = os.environ.get(name)
    if value is None or not value:
        raise RuntimeError(f"required environment variable is missing or empty: name={name}")
    return value


def optional_environment(name: str) -> str | None:
    value = os.environ.get(name, "")
    return value or None


def parse_positive_integer_or(name: str, default: int) -> int:
    """Biến TUỲ CHỌN có mặc định — khác parse_positive_integer() (bắt buộc).
    Dùng cho tham số vận hành thêm sau: deployment cũ không khai vẫn khởi động
    được thay vì chết lúc load_settings()."""
    if not os.environ.get(name, ""):
        return default
    return parse_positive_integer(name)


def parse_positive_integer(name: str) -> int:
    value = require_environment(name)
    try:
        parsed = int(value)
    except ValueError as error:
        raise RuntimeError(
            f"environment variable must be an integer: name={name}, value={value!r}"
        ) from error
    if parsed <= 0:
        raise RuntimeError(
            f"environment variable must be positive: name={name}, value={parsed}"
        )
    return parsed


def parse_positive_float(name: str) -> float:
    value = require_environment(name)
    try:
        parsed = float(value)
    except ValueError as error:
        raise RuntimeError(
            f"environment variable must be a number: name={name}, value={value!r}"
        ) from error
    if parsed <= 0:
        raise RuntimeError(
            f"environment variable must be positive: name={name}, value={parsed}"
        )
    return parsed


def load_prelabel_schema() -> PrelabelResponseSchema:
    """Đọc PRELABEL_RESPONSE_<TÊN_FIELD_HOA> — mỗi biến optional, thiếu thì
    giữ đúng giá trị mặc định (khớp IDP-Prelabel-Pipeline hiện tại). Không
    dùng require_environment(): admin chỉ cần set biến nào thật sự khác mặc
    định khi đổi provider, không phải khai lại toàn bộ field mỗi lần.

    Duyệt qua `fields()` thay vì liệt kê tay từng field: PrelabelResponseSchema
    có 10 field cùng một khuôn "PRELABEL_RESPONSE_<TÊN> hoặc mặc định", liệt kê
    tay nghĩa là một field mới trong dataclass phải nhớ sửa thêm ở đây."""
    overrides = {
        f.name: optional_environment(f"PRELABEL_RESPONSE_{f.name.upper()}")
        for f in dataclasses.fields(DEFAULT_PRELABEL_SCHEMA)
    }
    return dataclasses.replace(
        DEFAULT_PRELABEL_SCHEMA, **{name: value for name, value in overrides.items() if value}
    )


def load_settings() -> Settings:
    settings = Settings(
        database_url=require_environment("DATABASE_URL"),
        database_pool_min_size=parse_positive_integer("DATABASE_POOL_MIN_SIZE"),
        database_pool_max_size=parse_positive_integer("DATABASE_POOL_MAX_SIZE"),
        s3_internal_endpoint=optional_environment("S3_INTERNAL_ENDPOINT"),
        s3_public_endpoint=optional_environment("S3_PUBLIC_ENDPOINT"),
        s3_access_key_id=require_environment("S3_ACCESS_KEY_ID"),
        s3_secret_access_key=require_environment("S3_SECRET_ACCESS_KEY"),
        s3_region=require_environment("S3_REGION"),
        s3_addressing_style=require_environment("S3_ADDRESSING_STYLE"),
        s3_bucket=require_environment("S3_BUCKET"),
        s3_key_prefix=optional_environment("S3_KEY_PREFIX") or "",
        presigned_url_ttl_seconds=parse_positive_integer("S3_PRESIGNED_URL_TTL_SECONDS"),
        ingest_workers=parse_positive_integer("INGEST_WORKERS"),
        max_image_bytes=parse_positive_integer("MAX_IMAGE_BYTES"),
        max_annotation_bytes=parse_positive_integer("MAX_ANNOTATION_BYTES"),
        max_pdf_bytes=parse_positive_integer("MAX_PDF_BYTES"),
        large_file_workers=int(os.environ.get("LARGE_FILE_WORKERS", "4")),
        max_concurrent_uploads=parse_positive_integer("MAX_CONCURRENT_UPLOADS"),
        max_direct_upload_files=parse_positive_integer("MAX_DIRECT_UPLOAD_FILES"),
        max_direct_upload_bytes=parse_positive_integer("MAX_DIRECT_UPLOAD_BYTES"),
        idp_prelabel_url=require_environment("IDP_PRELABEL_URL"),
        prelabel_concurrency=parse_positive_integer("PRELABEL_CONCURRENCY"),
        prelabel_poll_interval_seconds=parse_positive_float("PRELABEL_POLL_INTERVAL_SECONDS"),
        prelabel_submit_timeout_seconds=parse_positive_float("PRELABEL_SUBMIT_TIMEOUT_SECONDS"),
        prelabel_session_timeout_seconds=parse_positive_float("PRELABEL_SESSION_TIMEOUT_SECONDS"),
        prelabel_schema=load_prelabel_schema(),
        pii_scan_model_url=require_environment("PII_SCAN_MODEL_URL"),
        pii_scan_model_token=require_environment("PII_SCAN_MODEL_TOKEN"),
        internal_service_key=require_environment("INTERNAL_SERVICE_KEY"),
        labelstudio_url=require_environment("LABELSTUDIO_URL"),
        labelstudio_refresh_token=require_environment("LABELSTUDIO_REFRESH_TOKEN"),
        labelstudio_webhook_secret=require_environment("LABELSTUDIO_WEBHOOK_SECRET"),
        storage_api_internal_url=require_environment("STORAGE_API_INTERNAL_URL"),
        # Mặc định = URL nội bộ: sai cho trình duyệt nhưng không làm hỏng gì
        # ngoài cái link, tốt hơn là bắt mọi deployment phải khai thêm 1 biến.
        labelstudio_public_url=(
            optional_environment("LABELSTUDIO_PUBLIC_URL")
            or require_environment("LABELSTUDIO_URL")
        ),
        # 10.000: sức chứa MỘT project Label Studio, tức "một phần việc giao
        # cho annotator to cỡ nào". Không phải giới hạn kỹ thuật của Label
        # Studio (TASKS_MAX_NUMBER = 1.000.000) mà là lựa chọn vận hành, và
        # nâng từ 500 lên vì 500 đẻ ra quá nhiều phần: bộ 1.357 ảnh đã thành 3
        # project, bộ 1 triệu ảnh thành 2.000.
        #
        # Nâng được là nhờ push_tasks() tự chia lô IMPORT_BATCH_TASKS — sức
        # chứa project không còn quyết định kích thước một request HTTP nữa,
        # nên 10.000 không kéo theo một POST 37 MB phải chui lọt timeout 30s.
        labelstudio_max_tasks_per_project=parse_positive_integer_or(
            "LABELSTUDIO_MAX_TASKS_PER_PROJECT", 10_000
        ),
    )
    if settings.database_pool_min_size > settings.database_pool_max_size:
        raise RuntimeError(
            "DATABASE_POOL_MIN_SIZE cannot exceed DATABASE_POOL_MAX_SIZE: "
            f"min={settings.database_pool_min_size}, max={settings.database_pool_max_size}"
        )
    return settings
