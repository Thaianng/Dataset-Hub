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

    # Secret DÙNG CHUNG cho caller nội bộ (NiFi, script vận hành) — không phải
    # per-user: các route này (claim work, commit ingest, presign) đại diện
    # một tiến trình tin cậy trong mạng nội bộ, không đại diện một người dùng
    # cụ thể, nên không cần bảng service_accounts riêng cho một lớp caller.
    # Xem storage_api/app.py::authenticate (middleware).
    internal_service_key: str = Field(min_length=16)


def require_environment(name: str) -> str:
    value = os.environ.get(name)
    if value is None or not value:
        raise RuntimeError(f"required environment variable is missing or empty: name={name}")
    return value


def optional_environment(name: str) -> str | None:
    value = os.environ.get(name, "")
    return value or None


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
        max_concurrent_uploads=parse_positive_integer("MAX_CONCURRENT_UPLOADS"),
        max_direct_upload_files=parse_positive_integer("MAX_DIRECT_UPLOAD_FILES"),
        max_direct_upload_bytes=parse_positive_integer("MAX_DIRECT_UPLOAD_BYTES"),
        idp_prelabel_url=require_environment("IDP_PRELABEL_URL"),
        prelabel_concurrency=parse_positive_integer("PRELABEL_CONCURRENCY"),
        prelabel_poll_interval_seconds=parse_positive_float("PRELABEL_POLL_INTERVAL_SECONDS"),
        prelabel_submit_timeout_seconds=parse_positive_float("PRELABEL_SUBMIT_TIMEOUT_SECONDS"),
        prelabel_session_timeout_seconds=parse_positive_float("PRELABEL_SESSION_TIMEOUT_SECONDS"),
        prelabel_schema=load_prelabel_schema(),
        internal_service_key=require_environment("INTERNAL_SERVICE_KEY"),
    )
    if settings.database_pool_min_size > settings.database_pool_max_size:
        raise RuntimeError(
            "DATABASE_POOL_MIN_SIZE cannot exceed DATABASE_POOL_MAX_SIZE: "
            f"min={settings.database_pool_min_size}, max={settings.database_pool_max_size}"
        )
    return settings
