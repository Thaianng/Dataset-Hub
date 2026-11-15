from datetime import date, datetime
from storage_api.task_contracts import TaskContract
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
ShardPrefix = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{1,4}$")]
Identifier = Annotated[str, Field(min_length=1, max_length=128)]
FileName = Annotated[str, Field(min_length=1, max_length=1024)]
ObjectKey = Annotated[str, Field(min_length=1, max_length=1024)]


Slug = Annotated[
    str,
    StringConstraints(
        pattern=r"^[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)?$", min_length=1, max_length=128
    ),
]
DatasetStatus = Literal["draft", "published", "deprecated", "disabled"]
# 'restricted'/'confidential' = mức nhạy cảm cao hơn 'private', hiển thị cảnh
# báo trên UI — chưa gắn logic enforce access riêng theo mức này.
Visibility = Literal["private", "internal", "public", "restricted", "confidential"]
Gated = Literal["none", "auto", "manual"]
# editor = mọi thao tác như owner trừ xoá dataset và quản lý dataset_members
# (xem deps.py::require_owner, routers/datasets.py). viewer = chỉ đọc.
DatasetRole = Literal["viewer", "editor"]
# Bậc thang, không phải nhãn rời: mỗi mức là điều kiện của mức sau.
Readiness = Literal["empty", "unlabeled", "partial_labels", "ready"]
SizeBucket = Literal["<1K", "1K-100K", "100K-1M", ">1M"]
Vocabulary = Annotated[list[Identifier], Field(max_length=64)]
# Người thực hiện một hành động để lại vết trong dữ liệu (nộp nhãn, đóng băng
# version, đăng ký nguồn...). Mọi route HTTP user-facing GHI ĐÈ field này bằng
# display_name của API key đã xác thực (deps.py::stamp_creator) — client không
# tự khai mình là ai, cùng nguyên tắc đã áp cho `owner` của DatasetCreateRequest
# (bỏ hẳn) và cho pii-scan run (không có field). Field vẫn nằm trong request
# model vì các worker nội bộ (prelabel_worker, labelstudio_sync, parquet_split,
# annotation_auto) dựng thẳng object Python KHÔNG qua HTTP và tự khai người
# thực hiện của chúng; và vì `extra="forbid"` sẽ 422 nếu client cũ gửi lên một
# field không còn tồn tại.
CreatorName = Annotated[
    str,
    Field(
        min_length=1,
        max_length=128,
        description=(
            "Bị server ghi đè bằng danh tính của X-API-Key trên mọi route HTTP — "
            "giá trị client gửi lên chỉ được giữ cho caller nội bộ (X-Service-Key)."
        ),
    ),
]


# ── Metadata mức bộ dữ liệu ────────────────────────────────────────────────────
class DatasetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    slug: Slug
    pretty_name: Annotated[str, Field(min_length=1, max_length=256)]
    # owner KHÔNG còn ở đây: server tự gán owner_id từ current_user đã xác
    # thực (app.py::create_dataset), client không tự khai mình là ai.
    status: DatasetStatus = "draft"
    visibility: Visibility = "private"
    gated: Gated = "none"
    is_synthetic: bool = False
    license: Identifier | None = None
    task_categories: Vocabulary = []
    languages: Vocabulary = []
    tags: Vocabulary = []
    annotations_creators: Vocabulary = []
    description: Annotated[str, Field(max_length=4096)] = ""
    card_markdown: Annotated[str, Field(max_length=1_000_000)] | None = None
    metadata: dict[str, JsonValue] = {}


class DatasetUpdateRequest(BaseModel):
    """Chỉ field gửi lên mới bị đổi — `None` nghĩa là không đụng tới, nên không
    có cách nào xoá `license` bằng PATCH. Đó là chủ ý: xoá là hành động khác."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pretty_name: Annotated[str, Field(min_length=1, max_length=256)] | None = None
    # Chuyển quyền sở hữu: chỉ admin được phép set field này (app.py enforce),
    # giá trị là display_name của user đích — resolve sang owner_id ở
    # db/datasets.py::update_dataset trước khi UPDATE.
    new_owner_display_name: Identifier | None = None
    status: DatasetStatus | None = None
    visibility: Visibility | None = None
    gated: Gated | None = None
    is_synthetic: bool | None = None
    license: Identifier | None = None
    task_categories: Vocabulary | None = None
    languages: Vocabulary | None = None
    tags: Vocabulary | None = None
    annotations_creators: Vocabulary | None = None
    description: Annotated[str, Field(max_length=4096)] | None = None
    card_markdown: Annotated[str, Field(max_length=1_000_000)] | None = None
    metadata: dict[str, JsonValue] | None = None


class DatasetResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    dataset_id: UUID
    slug: str
    pretty_name: str
    owner: str
    status: DatasetStatus
    visibility: Visibility
    gated: Gated
    is_synthetic: bool
    license: str | None
    task_categories: list[str]
    languages: list[str]
    tags: list[str]
    annotations_creators: list[str]
    description: str
    card_markdown: str | None
    metadata: dict[str, JsonValue]
    created_at: datetime
    updated_at: datetime

    # Không NULL = đang ở Trash — xem schema.sql phần "Trash".
    deleted_at: datetime | None = None
    delete_at: datetime | None = None

    # Suy ra từ dữ liệu thật, không lưu — xem view dataset_readiness.
    readiness: Readiness
    modalities: list[str]
    formats: list[str]
    size_bucket: SizeBucket
    n_assets: int
    n_labeled_assets: int
    n_unlabeled_assets: int
    n_annotation_sets: int
    n_frozen_versions: int


class DatasetSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query: Annotated[str, Field(min_length=1, max_length=256)] | None = None
    owner_ids: Annotated[list[UUID], Field(min_length=1, max_length=64)] | None = None
    status: DatasetStatus | None = None
    visibility: Visibility | None = None
    is_synthetic: bool | None = None
    license: Identifier | None = None
    # Lọc chính của hàng đợi công việc: 'ready' = đủ nhãn,
    # ['unlabeled','partial_labels'] = thiếu nhãn.
    readiness: Annotated[list[Readiness], Field(min_length=1, max_length=4)] | None = None
    tags: Vocabulary | None = None
    task_categories: Vocabulary | None = None
    languages: Vocabulary | None = None
    modalities: Vocabulary | None = None
    formats: Vocabulary | None = None
    size_buckets: Annotated[list[SizeBucket], Field(max_length=4)] | None = None
    metadata_contains: dict[str, JsonValue] | None = None
    # False (mặc định) = chỉ dataset đang sống, WHERE deleted_at IS NULL —
    # khớp mọi UI hiện có không biết gì về Trash. True = CHỈ trả dataset đang
    # ở Trash — hai chế độ loại trừ nhau, Trash là một view khác hẳn, không
    # phải một facet cộng thêm vào danh sách sống.
    include_trashed: bool = False
    limit: Annotated[int, Field(ge=1, le=500)] = 100
    offset: Annotated[int, Field(ge=0, le=100_000)] = 0


class DatasetTaskCoverage(BaseModel):
    model_config = ConfigDict(frozen=True)

    task: str
    label: str
    n_labeled_assets: Annotated[int, Field(ge=0)] | None


TaskCoverageState = Literal["ready", "pending", "failed", "updating"]


class DatasetCover(BaseModel):
    model_config = ConfigDict(frozen=True)

    content_sha256: Sha256Hex
    original_name: str


class DatasetCatalogItem(DatasetResponse):
    cover: DatasetCover | None
    task_coverage: list[DatasetTaskCoverage]
    task_coverage_state: TaskCoverageState
    task_coverage_error: str | None


class DatasetSearchResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[DatasetCatalogItem]
    total: int


class PurgeResult(BaseModel):
    """Trả về sau khi purge — số blob CAS thật sự dọn theo cùng shape mà
    garbage.py::collect_orphan_blobs_among() đã trả, thay vì chỉ 204 im lặng."""

    model_config = ConfigDict(frozen=True)

    deleted_blobs: int
    bytes_freed: int


class DatasetMemberUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Client biết TÊN người muốn chia sẻ, không biết user_id — cùng quy ước
    # với DatasetUpdateRequest.new_owner_display_name, resolve ở db/datasets.py.
    display_name: Identifier
    role: DatasetRole


class DatasetMemberResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: UUID
    display_name: str
    role: DatasetRole
    added_by: str
    created_at: datetime


class AuditLogEntry(BaseModel):
    """SEC-09/AUD-02: xem ghi chú phạm vi ở schema.sql::audit_log và
    db/audit.py — chỉ hành động quản trị/thay đổi quyền, không phải access
    log đầy đủ."""

    model_config = ConfigDict(frozen=True)

    audit_id: int
    at: datetime
    actor: str | None
    action: str
    dataset_id: UUID | None
    detail: dict[str, JsonValue]


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[AuditLogEntry]
    total: int


PublishRequestStatus = Literal["pending", "approved", "rejected"]


class PublishRequestResponse(BaseModel):
    """GOV-10, xem ghi chú phạm vi ở schema.sql::publish_requests — chỉ
    draft -> published qua PATCH bị chặn, không phải toàn bộ vòng đời."""

    model_config = ConfigDict(frozen=True)

    request_id: UUID
    dataset_id: UUID
    requested_by: str
    requested_at: datetime
    status: PublishRequestStatus
    reviewed_by: str | None
    reviewed_at: datetime | None
    note: str


class PublishReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    note: Annotated[str, Field(max_length=1024)] = ""


class AnnotationFormatInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    annotation_format: str
    label: str
    media_type: str
    # single_file = một file chung cho cả bộ (COCO). per_asset = một file mỗi ảnh (YOLO).
    cardinality: Literal["single_file", "per_asset"]
    file_extensions: list[str]


class TaskInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    task: str
    label: str
    category: str
    modalities: list[str]
    allowed_formats: list[str]
    default_format: str
    formats: list[AnnotationFormatInfo]
    annotation_contract: TaskContract


# ── Danh tính gọi API ──────────────────────────────────────────────────────────
class UserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    display_name: Identifier
    is_admin: bool = False
    is_annotator: bool = False
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=8, max_length=256)
    email: str = ""

    @model_validator(mode="after")
    def require_credentials_pair(self) -> "UserCreateRequest":
        if self.is_admin and self.is_annotator:
            raise ValueError("An Annotator cannot be an Admin Hub")
        return self


class UserCreateResponse(BaseModel):
    """api_key hiện ra ĐÚNG MỘT LẦN trong response này — DB chỉ giữ hash, nên
    key mất là mất hẳn, không có đường lấy lại (chỉ tạo user mới)."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    display_name: str
    is_admin: bool
    api_key: str | None
    is_annotator: bool = False


class UserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    display_name: Identifier | None = None
    is_admin: bool | None = None
    is_annotator: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> "UserUpdateRequest":
        if self.is_admin and self.is_annotator:
            raise ValueError("An Annotator cannot be an Admin Hub")
        if self.display_name is None and self.is_admin is None and self.is_annotator is None:
            raise ValueError("at least one of display_name or is_admin is required")
        return self


class UserLoginSetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=8, max_length=256)
    email: str


class UserDatasetAccessResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    dataset_id: UUID
    slug: str
    pretty_name: str
    access_role: Literal["owner", "editor", "viewer"]


class AdminUserResponse(BaseModel):
    model_config = ConfigDict(frozen=True)
    is_annotator: bool

    user_id: UUID
    display_name: str
    is_admin: bool
    is_active: bool
    cvat_lockout_pending: bool
    has_api_key: bool
    has_password_login: bool
    created_at: datetime
    datasets: list[UserDatasetAccessResponse]


# ── T0: xin chỗ đổ byte vào landing ────────────────────────────────────────────
class PresignItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    original_name: FileName


class PresignBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    source_system: Identifier
    items: Annotated[list[PresignItem], Field(min_length=1, max_length=1000)]


class LandingTarget(BaseModel):
    model_config = ConfigDict(frozen=True)

    landing_key: str
    original_name: str
    url: str
    headers: dict[str, str]


class PresignBatchResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    bucket: str
    expires_in_seconds: int
    items: list[LandingTarget]


# ── T2 + T3: hash, probe, copy sang CAS, ghi bảng ──────────────────────────────
class CommitItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    landing_key: ObjectKey
    original_name: FileName
    original_path: Annotated[str, Field(max_length=2048)] | None = None
    attrs: dict[str, JsonValue] = Field(default_factory=dict)


class IngestCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    batch_id: Identifier
    dataset_id: UUID
    source_system: Identifier
    items: Annotated[list[CommitItem], Field(min_length=1, max_length=1000)]


class IngestItemResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    item_index: int
    landing_key: str
    original_name: str
    original_path: str | None
    status: Literal["new", "duplicate_in_batch", "duplicate_in_lake", "quarantined"]
    content_sha256: Sha256Hex | None
    alias_id: UUID | None
    error: str | None
    replaced_alias_id: UUID | None = None


class IngestBatchReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    batch_id: str
    status: str
    n_scanned: int
    n_new: int
    n_dup_in_batch: int
    n_dup_in_lake: int
    n_corrupt: int
    items: list[IngestItemResult]
    replayed: bool = False


# ── Query ──────────────────────────────────────────────────────────────────────
class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    query: Annotated[str, Field(max_length=500)] = ""
    source_system: Identifier | None = None
    mime: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    shard_prefix: ShardPrefix | None = None
    attrs_contains: dict[str, JsonValue] | None = None
    limit: Annotated[int, Field(ge=1, le=500)] = 100
    cursor: str | None = None


class AliasItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    alias_id: UUID
    dataset_id: UUID
    content_sha256: Sha256Hex
    source_system: str
    original_name: str
    original_path: str | None
    s3_bucket: str
    s3_key: str
    mime: str
    size_bytes: int
    width: int
    height: int
    phash64: int
    attrs: dict[str, JsonValue]
    ingested_at: datetime
    url: str


class SearchResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[AliasItem]
    next_cursor: str | None


class ImageResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    content_sha256: Sha256Hex
    seq: int
    s3_bucket: str
    s3_key: str
    size_bytes: int
    mime: str
    width: int
    height: int
    channels: int
    phash64: int
    exif: dict[str, JsonValue]
    capture_ts: datetime | None
    first_seen_at: datetime
    status: str
    ingest_date: date
    alias_count: int
    url: str


class StatsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    n_images: int
    n_aliases: int
    n_active: int
    n_corrupt: int
    dedup_pct: float
    total_bytes: int


# ── Immutable annotation artifacts ────────────────────────────────────────────
class AnnotationCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    annotation_set_id: UUID
    dataset_id: UUID
    task: Identifier
    annotation_format: Identifier
    media_type: Annotated[str, Field(min_length=1, max_length=255)]
    source_system: Identifier
    original_name: FileName
    original_path: Annotated[str, Field(max_length=2048)] | None = None
    landing_key: ObjectKey
    created_by: CreatorName
    assets: Annotated[list[Sha256Hex], Field(max_length=10000)]
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    supersedes: UUID | None = None


class IngestSourceCreateRequest(BaseModel):
    """Đăng ký một nguồn để NiFi kéo về. API chỉ liệt kê, NiFi tải byte."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal[
        "s3", "http", "huggingface", "huggingface-labels", "huggingface-parquet",
        "modelscope",
    ]
    uri: Annotated[str, Field(min_length=1, max_length=2048)]
    source_system: Identifier
    created_by: CreatorName
    # False = dựng nguồn ở 'pending' và CHỜ người duyệt danh sách file trước
    # khi NiFi được giao việc (xem db/ingest_sources.py::create_source).
    # Mặc định True vì caller không phải UI — CLI, smoke test, và pha 2 tự
    # đăng ký nguồn nhãn Hugging Face — không có ai ngồi bấm nút duyệt.
    auto_start: bool = True


class IngestSourceResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_id: UUID
    dataset_id: UUID
    kind: str
    uri: str
    source_system: str
    status: str
    n_items: int
    n_fetched: int
    n_quarantined: int
    error_msg: str | None
    created_by: str
    # True = nguồn được dựng để chờ người duyệt. Nguồn nhãn mà pha 2 Hugging
    # Face tự đăng ký thừa hưởng giá trị này từ nguồn ảnh cha, nên "đã duyệt
    # ảnh thì cũng được duyệt nhãn" mà CLI vẫn chạy không người như cũ.
    needs_review: bool
    created_at: datetime
    updated_at: datetime


# 'waiting'  — chưa được giao cho NiFi lần nào
# 'fetching' — NiFi đã claim, chưa báo kết quả
# 'landed'   — đã có ảnh/nhãn vào registry
# 'quarantined' — máy loại sau khi tải (link chết, không phải ảnh…)
# 'excluded' — NGƯỜI loại trước khi tải, ở màn duyệt
IngestSourceItemStatus = Literal["waiting", "fetching", "unpacking", "landed", "quarantined", "excluded"]


class IngestSourceItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    item_index: int
    # kind='s3': key trong bucket nguồn. http/huggingface: URL đầy đủ.
    locator: str
    # None với nguồn HTTP directory — autoindex không cho biết kích thước.
    size_bytes: int | None
    is_archive: bool
    status: IngestSourceItemStatus
    quarantine_reason: str | None
    # Link có chữ ký/có hạn (auth_key, X-Amz-Expires…). locator được lưu vĩnh
    # viễn và dùng lại ở mọi lượt claim, nên link kiểu này sẽ chết — và bước
    # duyệt còn cộng thêm khoảng chờ người bấm. UI cảnh báo dựa vào hai field
    # này. `expires_at` là None khi biết link có hạn nhưng không đọc được
    # thời điểm (X-Amz-Expires là số giây kể từ lúc ký, không phải mốc).
    is_signed_url: bool
    expires_at: datetime | None
    # Byte đã đẩy lên S3, chỉ khác 0 với item đi đường FILE LỚN. Một file 89 GB
    # tải vài giờ mà UI chỉ hiện "đang tải" thì không phân biệt được với treo.
    bytes_downloaded: int
    # Số ảnh đã bung ra khỏi archive. Chỉ khác 0 ở pha 'unpacking' — pha này
    # dài hơn pha tải (đo thật: tải 2,5 giờ, bung 3 giờ cho 1 triệu ảnh) mà
    # bytes_downloaded thì đứng im, nên nó là tín hiệu tiến triển duy nhất.
    images_unpacked: int


class IngestSourceItemsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: IngestSourceResponse
    n_total: int
    n_selected: int
    n_selected_archives: int
    n_excluded: int
    n_landed: int
    n_quarantined: int
    # Tổng dung lượng phần ĐANG CHỌN — con số người dùng cần để biết mình sắp
    # kéo về bao nhiêu. 0 khi nguồn không báo size (HTTP directory).
    selected_bytes: int
    items: list[IngestSourceItem]
    next_offset: int | None


class IngestSourceItemSelectionRequest(BaseModel):
    """Bỏ hoặc chọn lại file ở màn duyệt. Đúng MỘT trong hai cách chỉ định.

    `match_glob` tồn tại vì một nguồn có thể tới 100k item: người dùng không
    tick tay hết được, và trang đang hiển thị chỉ là một phần nhỏ nên lọc
    phía client sẽ chỉ áp cho những gì tình cờ đang thấy.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    excluded: bool
    item_indexes: Annotated[list[int], Field(max_length=10_000)] | None = None
    match_glob: Annotated[str, Field(min_length=1, max_length=512)] | None = None

    @model_validator(mode="after")
    def check_exactly_one_selector(self) -> "IngestSourceItemSelectionRequest":
        if (self.item_indexes is None) == (self.match_glob is None):
            raise ValueError("cần đúng một trong hai: item_indexes hoặc match_glob")
        if self.item_indexes is not None and not self.item_indexes:
            raise ValueError("item_indexes rỗng — không có gì để đổi")
        return self


class IngestSourceItemSelectionResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: IngestSourceResponse
    n_changed: int


class SourceWorkItem(BaseModel):
    """Một việc cho NiFi. Phẳng vì NiFi map thẳng sang flowfile attribute."""

    model_config = ConfigDict(frozen=True)

    source_id: UUID
    item_index: int
    kind: str
    # s3: key trong bucket. http: URL đầy đủ.
    locator: str
    bucket: str | None
    # URL để NiFi tải bằng InvokeHTTP GET. Với s3 đây là presigned URL do API
    # sinh; với http là chính URL nguồn.
    #
    # Vì sao không dùng FetchS3Object: NiFi 2.10 không có tuỳ chọn path-style
    # cho processor đó ("Use Path Style Access" là dynamic property, không phải
    # property thật), nên nó dùng virtual-host style — mà
    # `vtsai-datalake.os-north-1.viettelcloud.vn` không resolve DNS (đã kiểm
    # chứng). Presigned URL vòng qua toàn bộ chuyện đó và không cần đặt
    # credential vào NiFi.
    fetch_url: str
    # Tên file để NiFi đặt vào flowfile. Tính ở server (sources.py::
    # derive_filename) chứ không phải bằng Expression Language, vì đuôi file
    # có thể nằm trong query string (CDN kiểu ModelScope) và EL không có
    # parser URL. Đây là thứ quyết định archive có được bung hay không.
    filename: str
    dataset_id: UUID
    source_system: str
    created_by: str


class PrelabelReplica(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str = Field(pattern=r"^https?://", max_length=2000)
    concurrency: int = Field(ge=1, le=16)


class PrelabelEndpointConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    preset: str | None = Field(max_length=80)
    url: str = Field(pattern=r"^https?://", max_length=2000)
    model: str = Field(min_length=1, max_length=200)
    task: Literal["object-detection", "text-detection", "document-layout"]
    prompt: str = Field(min_length=1, max_length=16000, pattern=r"\S")
    max_tokens: int = Field(ge=1, le=32768)
    temperature: float = Field(ge=0, le=2)
    concurrency: int | None = Field(default=None, ge=1, le=16)
    additional_endpoints: list[PrelabelReplica] = Field(default_factory=list, max_length=3)


class PrelabelReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_version: Identifier
    created_by: CreatorName


class PrelabelRunResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    endpoint_config: PrelabelEndpointConfig | None = None
    retry_of_run_id: UUID | None = None

    run_id: UUID
    dataset_id: UUID
    status: Literal["pending", "running", "paused", "merging", "done", "failed", "cancelled"]
    n_total: int
    n_done: int
    n_failed: int
    annotation_set_id: UUID | None
    dataset_version: str | None
    error_msg: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime


class PrelabelFailure(BaseModel):
    model_config = ConfigDict(frozen=True)

    content_sha256: Sha256Hex
    original_name: str
    retry_count: int = Field(ge=0)
    error_msg: str | None
    failed_at: datetime | None


class PrelabelFailuresResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int = Field(ge=0)
    items: list[PrelabelFailure]


class PrelabelResultItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    content_sha256: Sha256Hex
    original_name: str
    width: int | None
    height: int | None
    completed_at: datetime | None


class PrelabelResultsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int = Field(ge=0)
    items: list[PrelabelResultItem]


class PiiScanRunResponse(BaseModel):
    """SEC-07: quét toàn bộ ảnh của 1 dataset qua vision LLM tìm PII. Không có
    annotation_set_id/dataset_version như PrelabelRunResponse — kết quả PII
    là để người xem quyết định, không phải nhãn để train."""

    model_config = ConfigDict(frozen=True)

    run_id: UUID
    dataset_id: UUID
    status: Literal["pending", "running", "done", "failed", "cancelled"]
    n_total: int
    n_done: int
    n_failed: int
    n_flagged: int
    error_msg: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime


class PiiScanItemResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    content_sha256: Sha256Hex
    original_name: str
    status: Literal["pending", "done", "failed", "cancelled"]
    has_pii: bool | None
    detail: dict[str, JsonValue] | None
    error_msg: str | None


class CurrentUserResponse(BaseModel):
    """GET /v1/me — frontend gọi 1 lần sau khi dán API key để biết `is_admin`,
    dùng ẩn/hiện trang cấu hình provider prelabel (chỉ admin sửa được, xem
    routers/admin.py). Không phải cơ chế phân quyền: quyền thật luôn kiểm ở
    backend (require_owner/is_admin trong deps.py), model này chỉ để UI
    không hiện link dẫn tới trang mà chính user đó sẽ bị 403 khi bấm vào."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    display_name: str
    is_admin: bool


class AutoLabelCommitRequest(BaseModel):
    """Nhãn tới từ nguồn xa (huggingface-labels) — task/annotation_format
    KHÔNG được client khai, server tự đoán từ original_name. Xem
    storage_api.sources.detect_annotation_format và
    storage_api.annotation_auto.commit_auto_label."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    source_system: Identifier
    original_name: FileName
    landing_key: ObjectKey
    created_by: Identifier


class AutoLabelCommitResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["committed", "quarantined"]
    task: str | None = None
    annotation_format: str | None = None
    annotation_set_id: UUID | None = None
    reason: str | None = None


class LabelStudioProvisionRequest(BaseModel):
    """Mở (hoặc mở rộng) không gian gán nhãn cho một bộ dữ liệu.

    Không có `created_by`: người tạo lấy từ danh tính đã xác thực của request
    (X-API-Key), không phải chuỗi client tự khai — cùng nguyên tắc với
    DatasetCreateRequest, nơi `owner` đã bị bỏ khỏi body vì lý do đó.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    task: Identifier
    # Tự sinh từ task + nhãn nếu bỏ trống, xem storage_api/labelstudio_labelconfig.py.
    label_config: Annotated[str, Field(min_length=1, max_length=65536)] | None = None
    # Danh sách lớp nhãn để sinh label_config. Bỏ trống thì lấy `categories`
    # của file COCO đang active trong bộ (nếu có) — bộ đã prelabel hoặc đã
    # upload nhãn thì không phải gõ lại.
    labels: Annotated[list[Identifier], Field(max_length=500)] | None = None
    # Ghi đè LABELSTUDIO_MAX_TASKS_PER_PROJECT cho riêng lần này.
    max_tasks_per_project: Annotated[int, Field(gt=0, le=100_000)] | None = None


class LabelStudioProjectSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_id: int
    dataset_id: UUID
    task: str
    # Số thứ tự phần trong cùng (dataset, task) — 0-based trong DB, UI hiển
    # thị "Phần {shard_index + 1}".
    shard_index: int
    title: str
    url: str
    asset_count: int
    created_by: str
    created_at: datetime
    last_synced_at: datetime | None = None
    # Đang chờ worker chốt version (có annotation đổi từ lần sync gần nhất).
    sync_pending: bool = False
    last_annotation_set_id: UUID | None = None
    # Số thứ tự version nhãn CỦA RIÊNG PHẦN NÀY (v1 = lần chốt đầu tiên).
    # None nghĩa là chưa chốt lần nào.
    annotation_version: int | None = None
    last_error: str | None = None


class LabelStudioProvisionResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    dataset_id: UUID
    task: str
    projects: list[LabelStudioProjectSummary]
    created_project_count: int
    pushed_asset_count: int
    pushed_preannotation_count: int
    # Còn ảnh chưa được giao cho project nào: một lượt provision chỉ mở tối đa
    # LabelStudioProvision.MAX_SHARDS_PER_CALL phần để không giữ request HTTP
    # hàng phút với bộ hàng trăm nghìn ảnh. Gọi lại để mở tiếp.
    has_more_unassigned: bool = False


class LabelStudioProjectListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    projects: list[LabelStudioProjectSummary]


class LabelStudioProjectStatusResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_id: int
    task_number: int
    finished_task_number: int
    in_review_task_number: int | None = None
    approved_task_number: int | None = None
    rejected_task_number: int | None = None
    is_complete: bool


class ParquetSplitRequest(BaseModel):
    """File .parquet đã land — server tự mở, tách ảnh+nhãn theo hàng. Xem
    storage_api/parquet_split.py."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    source_system: Identifier
    landing_key: ObjectKey
    created_by: Identifier
    # Tên file .parquet GỐC (vd "train-00002-of-00010.parquet") — KHÁC
    # landing_key (key S3 sinh ngẫu nhiên lúc land). Dùng để đoán split
    # gốc (train/val/test) từ quy ước đặt tên HuggingFace, xem
    # storage_api/parquet_split.py::_detect_split_from_filename. Optional
    # để không phá request cũ nếu NiFi chưa kịp gửi field này.
    original_name: FileName | None = None


class ParquetSplitResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    n_rows: int
    n_images_committed: int
    n_images_quarantined: int
    annotation_set_id: UUID | None = None
    label_skip_reason: str | None = None


class PdfSplitRequest(BaseModel):
    """File .pdf đã land — server tự mở, render từng trang thành ảnh. Xem
    storage_api/pdf_split.py."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    source_system: Identifier
    landing_key: ObjectKey
    created_by: CreatorName
    # Tên file .pdf GỐC — KHÁC landing_key (key S3 sinh ngẫu nhiên lúc land).
    # Gắn vào attrs["source_pdf"] của mỗi trang để biết trang nào thuộc PDF
    # nào (annotation_set_assets không có khái niệm "file gốc").
    original_name: FileName | None = None
    # Độ phân giải render trang; 200 đủ đọc chữ, chọn cao hơn cho scan chữ nhỏ. Xem pdf_split.MIN_DPI/MAX_DPI.
    dpi: int = Field(default=200, ge=72, le=600)


class PdfSplitResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    n_pages: int
    n_images_committed: int
    n_images_quarantined: int
    content_sha256s: list[Sha256Hex] = Field(default_factory=list)


class AnnotationValidateRequest(BaseModel):
    """Kiểm file nhãn ĐÃ nằm ở landing trước khi commit. Không ghi gì."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    task: Identifier
    annotation_format: Identifier
    landing_key: ObjectKey
    original_name: FileName


class AnnotationMatchReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    # supported=False nghĩa là KHÔNG kiểm được, khác hẳn "kiểm rồi, khớp 0".
    supported: bool
    reason: str
    fits: bool
    referenced_count: int
    matched_count: int
    unmatched_count: int
    unmatched_references: list[str]
    # Reference khớp ≥2 ảnh khác nhau trong bộ (vd trùng tên qua 2 thư mục) —
    # KHÔNG được tự chọn đại 1 cái, phải báo rõ cho người nộp biết dùng full
    # path để phân biệt.
    ambiguous_count: int
    ambiguous_references: list[str]
    matched_hashes: list[Sha256Hex]
    dataset_asset_count: int
    coverage_pct: float
    record_count: int | None = None


class AnnotationSetResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    annotation_set_id: UUID
    canonical_annotation_set_id: UUID | None = None
    dataset_id: UUID
    content_sha256: Sha256Hex
    task: str
    annotation_format: str
    media_type: str
    source_system: str
    original_name: str
    original_path: str | None
    landing_key: str
    created_by: str
    metadata: dict[str, JsonValue]
    supersedes: UUID | None
    review_status: Literal["pending", "accepted", "rejected"]
    reviewed_by: str | None
    reviewed_at: datetime | None
    asset_reference_count: int
    assets: list[Sha256Hex]
    created_at: datetime
    s3_bucket: str
    s3_key: str
    size_bytes: int
    url: str
    replayed: bool = False


class AnnotationReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: Literal["accepted", "rejected"]


class AnnotationSetSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    task: Identifier | None = None
    annotation_format: Identifier | None = None
    source_system: Identifier | None = None
    asset_sha256: Sha256Hex | None = None
    metadata_contains: dict[str, JsonValue] | None = None
    # True: chỉ set chưa bị ai supersede — ẩn lịch sử relabel, chỉ hiện bản
    # đang thật sự gắn với ảnh. False (mặc định): hiện cả set cũ, không đổi
    # hành vi cho caller hiện có.
    active_only: bool = False
    effective_only: bool = False
    limit: Annotated[int, Field(ge=1, le=500)] = 100
    cursor: str | None = None


class AnnotationSetSearchResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[AnnotationSetResponse]
    next_cursor: str | None


class AnnotationRowsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    task: Identifier
    annotation_format: Identifier
    limit: Annotated[int, Field(ge=1, le=200)]


class VersionAnnotationRowsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task: Identifier
    annotation_format: Identifier
    split: Literal["train", "val", "test"] | None
    limit: Annotated[int, Field(ge=1, le=200)]


class AnnotationRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    annotation_set_id: UUID
    original_name: str
    asset_reference: str | None
    content_sha256: Sha256Hex | None
    label: JsonValue


class AnnotationRowsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    task: str
    annotation_format: str
    annotation_set_count: int
    total_rows: int
    rows: list[AnnotationRow]
    truncated: bool


# ── Đóng gói version ───────────────────────────────────────────────────────────
class VersionSelector(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: UUID
    cvat_reviewed_only: bool = False
    cvat_engagement_id: Annotated[int, Field(gt=0)] | None = None
    cvat_review_revision: Sha256Hex | None = None
    source_system: Identifier | None = None
    mime: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    min_width: Annotated[int, Field(gt=0)] | None = None
    min_height: Annotated[int, Field(gt=0)] | None = None


class SplitRatio(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    train: Annotated[int, Field(ge=0, le=100)] = 80
    val: Annotated[int, Field(ge=0, le=100)] = 10
    test: Annotated[int, Field(ge=0, le=100)] = 10

    @model_validator(mode="after")
    def check_total(self) -> "SplitRatio":
        total = self.train + self.val + self.test
        if total != 100:
            raise ValueError(f"split ratios must sum to 100: total={total}")
        return self


class FreezeVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_name: Identifier
    dataset_version: Identifier
    dataset_id: UUID
    created_by: CreatorName
    selector: VersionSelector
    split: SplitRatio = Field(default_factory=SplitRatio)


class VersionResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    dataset_name: str
    dataset_version: str
    manifest_uri: str
    members_uri: str
    manifest_sha256: Sha256Hex
    content_digest: Sha256Hex
    member_count: int
    seq_watermark: int
    split_counts: dict[str, int]
    selector: dict[str, JsonValue]
    frozen: bool
    created_by: str
    created_at: datetime
    dataset_id: UUID
    release_status: Literal["pending", "approved", "rejected"] = "pending"
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_note: str = ""
    pending_annotation_sets: int | None = None
    # A version spans multiple Iceberg data files, so it has no single signed URL.
    members_url: str | None = None
    # Iceberg IDs are signed 64-bit values and often exceed JavaScript's safe
    # integer range. Serialize them as decimal strings at the API boundary.
    members_snapshot_id: str
    snapshot_tag: str


class VersionReleaseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: VersionResponse
    manifest: dict[str, JsonValue]


class VersionReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["approved", "rejected"]
    expected_status: Literal["pending", "approved", "rejected"]
    note: Annotated[str, Field(max_length=4096)]

    @model_validator(mode="after")
    def require_rejection_reason(self) -> "VersionReviewRequest":
        if self.status == "rejected" and not self.note.strip():
            raise ValueError("a reason is required when rejecting or withdrawing a version")
        return self


class VersionMemberItem(BaseModel):
    """A frozen member with its self-contained display and object metadata."""

    model_config = ConfigDict(frozen=True)

    content_sha256: Sha256Hex
    split: str
    annotation_set_ids: list[str]
    alias_id: UUID
    dataset_id: UUID
    source_system: str
    original_name: str
    original_path: str | None
    s3_bucket: str
    s3_key: str
    mime: str
    size_bytes: int
    width: int
    height: int
    phash64: int
    attrs: dict[str, JsonValue]
    ingested_at: datetime
    url: str


class VersionMembersResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[VersionMemberItem]
    next_cursor: int | None
    member_count: int


class VersionStatsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    member_count: int
    labeled_member_count: int
    unlabeled_member_count: int
    annotation_set_count: int


class ActivityItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["image_batch", "annotation_submitted", "version_frozen"]
    actor: str | None
    at: datetime
    detail: dict[str, JsonValue]


class ActivitySearchResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[ActivityItem]
    total: int


class VersionCompareResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    dataset_name: str
    version_a: str
    version_b: str
    added_count: int
    removed_count: int
    common_count: int
    added_sample: list[Sha256Hex]
    removed_sample: list[Sha256Hex]
    annotation_sets_added: list[str]
    annotation_sets_removed: list[str]
    split_counts_a: dict[str, int]
    split_counts_b: dict[str, int]


class HealthResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: str


class PendingVersionReview(BaseModel):
    model_config = ConfigDict(frozen=True)

    dataset_id: UUID
    dataset_name: str
    dataset_version: str
    created_by: str
    created_at: datetime
    member_count: int


class PendingVersionReviews(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int
    items: list[PendingVersionReview]
