// Khớp 1-1 với storage_api/models.py — không thêm field không tồn tại ở backend.

// ── Từ vựng nhãn (GET /v1/tasks) ─────────────────────────────────────────────
// single_file = một file chung cho cả bộ (COCO). per_asset = một file mỗi ảnh (YOLO).
export type Cardinality = "single_file" | "per_asset";

export interface AnnotationFormatInfo {
  annotation_format: string;
  label: string;
  media_type: string;
  cardinality: Cardinality;
  file_extensions: string[];
}

export interface TaskInfo {
  task: string;
  label: string;
  category: string;
  modalities: string[];
  allowed_formats: string[];
  default_format: string;
  formats: AnnotationFormatInfo[];
  annotation_contract: {
    description: string;
    example_format: string;
    canonical_format: string;
    example: { [key: string]: JsonValue };
    schema: { [key: string]: JsonValue };
    cvat_formats: string[];
    limitations: string;
    rules: string[];
  };
}

// ── Metadata bộ dữ liệu ───────────────────────────────────────────────────────
export type DatasetStatus = "draft" | "published" | "deprecated" | "disabled";
export type Visibility = "private" | "internal" | "public" | "restricted" | "confidential";
export type Gated = "none" | "auto" | "manual";
export type SizeBucket = "<1K" | "1K-100K" | "100K-1M" | ">1M";
/** Bậc thang: mỗi mức là điều kiện của mức sau. Backend suy ra, không lưu. */
export type Readiness = "empty" | "unlabeled" | "partial_labels" | "ready";

export interface UploadSessionResponse {
  session_id: string;
  dataset_id: string;
  client_key: string;
  source_system: string;
  source_root: string;
  status: "scanning" | "uploading" | "completed" | "failed";
  discovered_files: number;
  total_bytes: number;
  uploaded_files: number;
  uploaded_bytes: number;
  committed_files: number;
  failed_files: number;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface DatasetResponse {
  dataset_id: string;
  slug: string;
  pretty_name: string;
  owner: string;
  status: DatasetStatus;
  visibility: Visibility;
  gated: Gated;
  is_synthetic: boolean;
  license: string | null;
  task_categories: string[];
  languages: string[];
  tags: string[];
  annotations_creators: string[];
  description: string;
  card_markdown: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  // Không null = đang ở Trash.
  deleted_at: string | null;
  delete_at: string | null;
  // Suy ra từ dữ liệu thật — không gửi lên khi tạo/sửa.
  readiness: Readiness;
  modalities: string[];
  formats: string[];
  size_bucket: SizeBucket;
  n_assets: number;
  n_labeled_assets: number;
  n_unlabeled_assets: number;
  n_annotation_sets: number;
  n_frozen_versions: number;
}

export interface DatasetSearchRequest {
  owner_ids?: string[] | null;
  query?: string | null;
  status?: DatasetStatus | null;
  visibility?: Visibility | null;
  is_synthetic?: boolean | null;
  license?: string | null;
  readiness?: Readiness[] | null;
  tags?: string[] | null;
  task_categories?: string[] | null;
  modalities?: string[] | null;
  formats?: string[] | null;
  size_buckets?: SizeBucket[] | null;
  metadata_contains?: Record<string, unknown> | null;
  // false (mặc định) = chỉ dataset đang sống. true = CHỈ dataset đang ở Trash
  // — hai chế độ loại trừ nhau, dùng cho trang Trash riêng.
  include_trashed?: boolean;
  limit?: number;
  offset?: number;
}

export interface LinkedDataset {
  dataset_id: string;
  slug: string;
  pretty_name: string;
  owner: string;
  is_synthetic: boolean;
}

export interface DatasetLinks {
  sources: LinkedDataset[];
  derived: LinkedDataset[];
  can_edit: boolean;
}

export interface DatasetTaskCoverage {
  task: string;
  label: string;
  n_labeled_assets: number | null;
}

export interface DatasetCatalogItem extends DatasetResponse {
  cover: { content_sha256: string; original_name: string } | null;
  task_coverage: DatasetTaskCoverage[];
  task_coverage_state: "ready" | "pending" | "failed" | "updating";
  task_coverage_error: string | null;
}

export interface DatasetSearchResponse {
  items: DatasetCatalogItem[];
  total: number;
}

export interface DatasetExportStatus {
  export_id: string;
  dataset_id: string;
  dataset_version: string | null;
  state: "queued" | "building" | "ready" | "failed" | "cancelled";
  filename: string;
  n_images: number;
  n_annotation_sets: number;
  total_files: number;
  processed_files: number;
  total_bytes: number;
  processed_bytes: number;
  size_bytes: number | null;
  error: string | null;
  expires_at: string;
}

export interface PurgeResult {
  deleted_blobs: number;
  bytes_freed: number;
}

export interface DatasetCreateRequest {
  dataset_id: string;
  slug: string;
  pretty_name: string;
  // owner KHÔNG có ở đây: server tự gán chủ sở hữu từ API key đã xác thực.
  status?: DatasetStatus;
  visibility?: Visibility;
  gated?: Gated;
  is_synthetic?: boolean;
  license?: string | null;
  task_categories?: string[];
  languages?: string[];
  tags?: string[];
  annotations_creators?: string[];
  description?: string;
  card_markdown?: string | null;
  metadata?: Record<string, unknown>;
}

// slug KHÔNG sửa được qua PATCH — nó là định danh trong URL, đổi sẽ phá link
// cũ. Backend dùng extra="forbid" nên gửi slug lên PATCH sẽ bị 422.
// Field không có trong object = không đụng tới (khác gửi null, sẽ xoá giá trị
// — chỉ metadata/license/card_markdown chấp nhận null để xoá).
export interface DatasetUpdateRequest {
  pretty_name?: string;
  // Chuyển quyền sở hữu — chỉ admin được phép set (server enforce), giá trị
  // là display_name của user đích, không phải owner cũ (đã bỏ, xem
  // storage_api/models.py::DatasetUpdateRequest).
  new_owner_display_name?: string;
  status?: DatasetStatus;
  visibility?: Visibility;
  gated?: Gated;
  is_synthetic?: boolean;
  license?: string | null;
  task_categories?: string[];
  languages?: string[];
  tags?: string[];
  annotations_creators?: string[];
  description?: string;
  card_markdown?: string | null;
  metadata?: Record<string, unknown>;
}

export interface PresignBatchResponse {
  bucket: string;
  expires_in_seconds: number;
  items: { landing_key: string; original_name: string; url: string; headers: Record<string, string> }[];
}

export interface IngestItemResult {
  item_index: number;
  landing_key: string;
  original_name: string;
  original_path: string | null;
  status: "new" | "duplicate_in_batch" | "duplicate_in_lake" | "quarantined";
  content_sha256: string | null;
  alias_id: string | null;
  error: string | null;
  replaced_alias_id: string | null;
}

export interface IngestBatchReport {
  batch_id: string;
  status: string;
  n_scanned: number;
  n_new: number;
  n_dup_in_batch: number;
  n_dup_in_lake: number;
  n_corrupt: number;
  items: IngestItemResult[];
  replayed: boolean;
}

// Nguồn xa để NiFi kéo về (byte không đi qua storage-api). Xem storage_api/sources.py.
export interface IngestSourceCreateRequest {
  kind: "s3" | "http" | "huggingface" | "modelscope";
  uri: string;
  source_system: string;
  created_by: string;
  // false = dựng nguồn ở 'pending' và chờ người duyệt danh sách file trước
  // khi NiFi được giao việc. Mặc định phía server là true.
  auto_start?: boolean;
}

export interface IngestSourceResponse {
  source_id: string;
  dataset_id: string;
  kind: string;
  uri: string;
  source_system: string;
  status: "pending" | "listing" | "ready" | "failed" | "done";
  // Số file SẼ kéo, không phải số file nguồn có: bỏ bớt ở màn duyệt thì con
  // số này giảm theo (storage_api/db/ingest_sources.py).
  n_items: number;
  n_fetched: number;
  n_quarantined: number;
  error_msg: string | null;
  created_by: string;
  // true = nguồn dựng ra để chờ người duyệt. Nguồn nhãn mà pha 2 Hugging Face
  // tự đăng ký thừa hưởng giá trị này từ nguồn ảnh cha.
  needs_review: boolean;
  created_at: string;
  updated_at: string;
}

export type IngestSourceItemStatus =
  | "waiting"
  | "fetching"
  // Pha BUNG của archive file lớn, tách khỏi "fetching". Hai pha nối tiếp
  // nhau và pha này DÀI HƠN (đo thật: tải 2,5 giờ, bung 3 giờ cho 1 triệu
  // ảnh). Gộp chung khiến UI nói "Đang tải" hàng giờ sau khi tải đã xong —
  // không phân biệt được với treo.
  | "unpacking"
  | "landed"
  | "quarantined"
  | "excluded";

export interface IngestSourceItem {
  item_index: number;
  locator: string;
  size_bytes: number | null;
  is_archive: boolean;
  status: IngestSourceItemStatus;
  quarantine_reason: string | null;
  // Link ký sẵn/có hạn. locator lưu vĩnh viễn và dùng lại ở mọi lượt claim,
  // nên link kiểu này sẽ chết — bước duyệt còn cộng thêm khoảng chờ người bấm.
  is_signed_url: boolean;
  // null khi biết link có hạn nhưng không đọc được mốc thời gian.
  expires_at: string | null;
  // Byte đã đẩy lên S3. Chỉ khác 0 với item đi đường FILE LỚN (> 5 GB) — với
  // file nhỏ qua NiFi thì luôn 0. Dùng để vẽ % ở pha "fetching".
  bytes_downloaded: number;
  // Số ảnh đã bung khỏi archive. Tín hiệu tiến triển duy nhất ở pha
  // "unpacking": lúc đó bytes_downloaded đã đứng im ở 100%.
  images_unpacked: number;
}

export interface IngestSourceItemsResponse {
  source: IngestSourceResponse;
  n_total: number;
  n_selected: number;
  n_selected_archives: number;
  n_excluded: number;
  n_landed: number;
  n_quarantined: number;
  selected_bytes: number;
  items: IngestSourceItem[];
  next_offset: number | null;
}

// Đúng MỘT trong item_indexes / match_glob — server 422 nếu gửi cả hai hoặc
// không cái nào.
export interface IngestSourceItemSelectionRequest {
  excluded: boolean;
  item_indexes?: number[];
  match_glob?: string;
}

export interface IngestSourceItemSelectionResponse {
  source: IngestSourceResponse;
  n_changed: number;
}

export interface PrelabelEndpointConfig {
  concurrency?: number | null;
  additional_endpoints?: { url: string; concurrency: number }[];
  preset: string | null;
  url: string;
  model: string;
  task: "object-detection" | "text-detection" | "document-layout";
  prompt: string;
  max_tokens: number;
  temperature: number;
}

export interface PrelabelRunResponse {
  retry_of_run_id: string | null;
  endpoint_config: PrelabelEndpointConfig | null;
  run_id: string;
  dataset_id: string;
  status: "pending" | "running" | "paused" | "merging" | "done" | "failed" | "cancelled";
  n_total: number;
  n_done: number;
  n_failed: number;
  annotation_set_id: string | null;
  dataset_version: string | null;
  error_msg: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export type PrelabelFailure = {
  content_sha256: string;
  original_name: string;
  retry_count: number;
  error_msg: string | null;
  failed_at: string | null;
};

export type PrelabelFailuresResponse = { total: number; items: PrelabelFailure[] };

export type PrelabelResultItem = {
  content_sha256: string;
  original_name: string;
  width: number | null;
  height: number | null;
  completed_at: string | null;
};

export type PrelabelResultsResponse = { total: number; items: PrelabelResultItem[] };

// SEC-07: quét PII qua vision LLM. Không có annotation_set_id/dataset_version
// như PrelabelRunResponse — kết quả là để người xem quyết định, không phải
// nhãn để train.
export interface PiiScanRunResponse {
  run_id: string;
  dataset_id: string;
  status: "pending" | "running" | "done" | "failed" | "cancelled";
  n_total: number;
  n_done: number;
  n_failed: number;
  n_flagged: number;
  error_msg: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface PiiScanItemResponse {
  content_sha256: string;
  original_name: string;
  status: "pending" | "done" | "failed" | "cancelled";
  has_pii: boolean | null;
  detail: { has_pii?: boolean; categories?: string[]; reason?: string } | null;
  error_msg: string | null;
}

export interface CurrentUserResponse {
  user_id: string;
  display_name: string;
  is_admin: boolean;
}

// ── Quản trị user (admin) ────────────────────────────────────────────────────
export interface UserCreateRequest {
  is_annotator?: boolean;
  username: string;
  password: string;
  email?: string;
  display_name: string;
  is_admin?: boolean;
}

// api_key hiện ra ĐÚNG MỘT LẦN trong response này — không lưu lại được, backend
// chỉ giữ hash (xem storage_api/models.py::UserCreateResponse).
export interface UserCreateResponse {
  is_annotator?: boolean;
  user_id: string;
  display_name: string;
  is_admin: boolean;
  api_key: string | null;
}

export type UserDatasetAccessRole = "owner" | "editor" | "viewer";

export interface UserDatasetAccessResponse {
  dataset_id: string;
  slug: string;
  pretty_name: string;
  access_role: UserDatasetAccessRole;
}

export interface AdminUserResponse {
  is_annotator?: boolean;
  user_id: string;
  display_name: string;
  is_admin: boolean;
  is_active: boolean;
  /** Đã khoá ở Hub nhưng chưa khoá xong bên CVAT — bấm Xoá lại để chạy nốt. */
  cvat_lockout_pending: boolean;
  has_api_key: boolean;
  has_password_login: boolean;
  created_at: string;
  datasets: UserDatasetAccessResponse[];
}

export interface UserUpdateRequest {
  is_annotator?: boolean;
  display_name?: string;
  is_admin?: boolean;
}

// ── Chia sẻ dataset theo user (viewer/editor) ────────────────────────────────
// editor = mọi thao tác như owner trừ xoá dataset và quản lý dataset_members.
// viewer = chỉ đọc. Xem storage_api/models.py::DatasetRole.
export type DatasetRole = "viewer" | "editor";

export interface DatasetMemberUpsertRequest {
  display_name: string;
  role: DatasetRole;
}

export interface DatasetMemberResponse {
  user_id: string;
  display_name: string;
  role: DatasetRole;
  added_by: string;
  created_at: string;
}

// SEC-09/AUD-02, phạm vi tối thiểu — chỉ hành động quản trị/thay đổi quyền,
// không phải access log đầy đủ. Xem storage_api/models.py::AuditLogEntry.
export interface AuditLogEntry {
  audit_id: number;
  at: string;
  actor: string | null;
  action: string;
  dataset_id: string | null;
  detail: Record<string, unknown>;
}

export interface AuditLogResponse {
  items: AuditLogEntry[];
  total: number;
}

// GOV-10, phạm vi tối thiểu — chỉ chặn draft -> published qua PATCH. Xem
// storage_api/models.py::PublishRequestResponse.
export type PublishRequestStatus = "pending" | "approved" | "rejected";

export interface PublishRequestResponse {
  request_id: string;
  dataset_id: string;
  requested_by: string;
  requested_at: string;
  status: PublishRequestStatus;
  reviewed_by: string | null;
  reviewed_at: string | null;
  note: string;
}

export interface AliasItem {
  alias_id: string;
  dataset_id: string;
  content_sha256: string;
  source_system: string;
  original_name: string;
  original_path: string | null;
  s3_bucket: string;
  s3_key: string;
  mime: string;
  size_bytes: number;
  width: number;
  height: number;
  phash64: number;
  attrs: Record<string, unknown>;
  ingested_at: string;
  url: string;
}

export interface SearchResponse {
  items: AliasItem[];
  next_cursor: string | null;
}

export interface SearchRequest {
  dataset_id: string;
  query?: string;
  source_system?: string | null;
  mime?: string | null;
  shard_prefix?: string | null;
  attrs_contains?: Record<string, unknown> | null;
  limit?: number;
  cursor?: string | null;
}

export interface AnnotationSetResponse {
  annotation_set_id: string;
  dataset_id: string;
  content_sha256: string;
  task: string;
  annotation_format: string;
  media_type: string;
  source_system: string;
  original_name: string;
  original_path: string | null;
  landing_key: string;
  created_by: string;
  metadata: Record<string, unknown>;
  supersedes: string | null;
  review_status: "pending" | "accepted" | "rejected";
  reviewed_by: string | null;
  reviewed_at: string | null;
  asset_reference_count: number;
  assets: string[];
  created_at: string;
  s3_bucket: string;
  s3_key: string;
  size_bytes: number;
  url: string;
  replayed: boolean;
}

export interface AnnotationSetSearchResponse {
  items: AnnotationSetResponse[];
  next_cursor: string | null;
}

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };

export interface AnnotationRow {
  annotation_set_id: string;
  original_name: string;
  asset_reference: string | null;
  content_sha256: string | null;
  label: JsonValue;
}

export interface AnnotationRowsResponse {
  task: string;
  annotation_format: string;
  annotation_set_count: number;
  total_rows: number;
  rows: AnnotationRow[];
  truncated: boolean;
}

export interface AnnotationSetSearchRequest {
  dataset_id: string;
  task?: string | null;
  annotation_format?: string | null;
  source_system?: string | null;
  asset_sha256?: string | null;
  metadata_contains?: Record<string, unknown> | null;
  // true: chỉ set chưa bị ai supersede — ẩn lịch sử relabel.
  active_only?: boolean;
  limit?: number;
  cursor?: string | null;
}

export interface FreezeVersionRequest {
  dataset_name: string;
  dataset_version: string;
  dataset_id: string;
  created_by: string;
  selector: { dataset_id: string; source_system?: string; mime?: string; min_width?: number; min_height?: number };
  split?: { train: number; val: number; test: number };
}

export interface VersionResponse {
  pending_annotation_sets: number | null;
  release_status: "pending" | "approved" | "rejected";
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string;
  dataset_name: string;
  dataset_version: string;
  manifest_uri: string;
  // Points to the dataset_state partition. The exact version is pinned by snapshot ID.
  members_uri: string;
  manifest_sha256: string;
  content_digest: string;
  member_count: number;
  seq_watermark: number;
  split_counts: Record<string, number>;
  selector: Record<string, unknown>;
  frozen: boolean;
  created_by: string;
  created_at: string;
  dataset_id: string;
  // Luôn null kể từ khi member nằm trong Iceberg: một version trải trên nhiều
  // data file nên không ký được một presigned URL duy nhất. Đọc member qua
  // getVersionMembers().
  members_url: string | null;
  members_snapshot_id: string;
  snapshot_tag: string;
}

// A frozen member includes immutable alias and object metadata.
export interface VersionMemberItem {
  content_sha256: string;
  split: string;
  annotation_set_ids: string[];
  alias_id: string;
  dataset_id: string;
  source_system: string;
  original_name: string;
  original_path: string | null;
  s3_bucket: string;
  s3_key: string;
  mime: string;
  size_bytes: number;
  width: number;
  height: number;
  phash64: number;
  attrs: Record<string, unknown>;
  ingested_at: string;
  url: string;
}

export interface VersionMembersResponse {
  items: VersionMemberItem[];
  next_cursor: number | null;
  member_count: number;
}

export interface VersionStatsResponse {
  member_count: number;
  labeled_member_count: number;
  unlabeled_member_count: number;
  annotation_set_count: number;
}

// annotation_sets_snapshot[annotation_set_id] in manifest.json.
export interface AnnotationSetSnapshotEntry {
  dataset_id?: string;
  content_sha256?: string;
  task: string;
  annotation_format: string;
  media_type?: string;
  source_system?: string;
  created_by?: string;
  created_at?: string;
  asset_reference_count?: number;
  original_name?: string;
  original_path?: string | null;
  landing_key?: string;
  metadata?: Record<string, unknown>;
  supersedes?: string | null;
  review_status?: "pending" | "accepted" | "rejected";
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  assets?: string[];
  s3_bucket?: string;
  s3_key?: string;
  size_bytes?: number;
}

export interface VersionManifest {
  format: string;
  dataset_name: string;
  dataset_version: string;
  created_by: string;
  created_at: string;
  selector: Record<string, unknown>;
  split: Record<string, number>;
  seq_watermark: number;
  member_count: number;
  split_counts: Record<string, number>;
  members_uri: string;
  members_columns: string[];
  annotation_sets_snapshot: Record<string, AnnotationSetSnapshotEntry>;
  manifest_sha256: string;
  manifest_sha256_algorithm: string;
  content_digest: string;
  content_digest_algorithm: string;
}

export interface VersionCompareResponse {
  dataset_name: string;
  version_a: string;
  version_b: string;
  added_count: number;
  removed_count: number;
  common_count: number;
  added_sample: string[];
  removed_sample: string[];
  annotation_sets_added: string[];
  annotation_sets_removed: string[];
  split_counts_a: Record<string, number>;
  split_counts_b: Record<string, number>;
}

export type ActivityKind =
  | "image_batch"
  | "annotation_submitted"
  | "version_frozen";

export interface ActivityItem {
  kind: ActivityKind;
  actor: string | null;
  at: string;
  detail: Record<string, unknown>;
}

export interface ActivitySearchResponse {
  items: ActivityItem[];
  total: number;
}

export interface StatsResponse {
  n_images: number;
  n_aliases: number;
  n_active: number;
  n_corrupt: number;
  dedup_pct: number;
  total_bytes: number;
}

/** Kết quả đối chiếu nhãn với ảnh thật trong bộ (POST /v1/annotations/validate). */
export interface AnnotationMatchReport {
  record_count: number | null;
  /** false = KHÔNG kiểm được, khác hẳn "kiểm rồi và khớp 0". */
  supported: boolean;
  reason: string;
  fits: boolean;
  referenced_count: number;
  matched_count: number;
  unmatched_count: number;
  unmatched_references: string[];
  // Reference khớp ≥2 ảnh khác nhau (vd trùng tên qua 2 thư mục) — không tự
  // chọn đại, phải dùng full path (original_path lúc upload) để phân biệt.
  ambiguous_count: number;
  ambiguous_references: string[];
  matched_hashes: string[];
  dataset_asset_count: number;
  coverage_pct: number;
}

// ── Label Studio: không gian gán nhãn của một bộ ─────────────────────────────
// Một bộ lớn được cắt thành nhiều "phần" (project bên Label Studio); MỖI PHẦN
// có chuỗi version nhãn riêng trong Dataset Hub, nên `annotation_version` là
// số thứ tự version của riêng phần đó, không phải của cả bộ.
export interface LabelStudioProjectSummary {
  project_id: number;
  dataset_id: string;
  task: string;
  shard_index: number;
  title: string;
  url: string;
  asset_count: number;
  created_by: string;
  created_at: string;
  last_synced_at: string | null;
  sync_pending: boolean;
  last_annotation_set_id: string | null;
  annotation_version: number | null;
  last_error: string | null;
}

export interface LabelStudioProvisionRequest {
  task: string;
  label_config?: string;
  labels?: string[];
  max_tasks_per_project?: number;
}

export interface LabelStudioProvisionResponse {
  dataset_id: string;
  task: string;
  projects: LabelStudioProjectSummary[];
  created_project_count: number;
  pushed_asset_count: number;
  pushed_preannotation_count: number;
  has_more_unassigned: boolean;
}

export interface LabelStudioProjectListResponse {
  projects: LabelStudioProjectSummary[];
}

export interface LabelStudioProjectStatusResponse {
  project_id: number;
  task_number: number;
  finished_task_number: number;
  in_review_task_number: number | null;
  approved_task_number: number | null;
  rejected_task_number: number | null;
  is_complete: boolean;
}

export interface CVATTask {
  task_id: number;
  project_id: number | null;
  dataset_id: string;
  task: string;
  title: string;
  created_by: string;
  created_at: string;
  request_id: string | null;
  ready: boolean;
  last_annotation_set_id: string | null;
}

export interface CVATSyncStatus {
  task_id: number;
  state: "pending" | "synced" | "error";
  error: string | null;
  approved_jobs: number;
  total_jobs: number;
}

export interface CVATReviewSummary {
  engagement_id: number | null;
  released_version: string | null;
  release_error: string | null;
  managed: boolean;
  total_images: number;
  reviewed_images: number;
  pending_images: number;
  tasks: CVATSyncStatus[];
}

export interface ImageRevision {
  annotation_set_id: string;
  task: string;
  source_system: string;
  created_by: string;
  created_at: string;
  review_status: string;
}
export interface ImageLabels extends ImageRevision {
  annotation_format: string;
  label: JsonValue;
}
export interface ImageSummary {
  content_sha256: string;
  label_count: number | null;
  status: "unlabeled" | "labeled";
}
export interface ImageWorkspace {
  labels: ImageLabels[];
  history: ImageRevision[];
  history_cursor: string | null;
  edit_targets: { task: string; task_id: number; job_id: number; frame: number; url: string }[];
  can_edit: boolean;
}

export interface WorkingState {
  can_edit?: boolean;
  base_version: string | null;
  reverting_to: string | null;
  generation: number;
}

export interface VersionImageChange {
  asset_id: string;
  image_before: AliasItem | null;
  image_after: AliasItem | null;
  image_changed: boolean;
  labels_changed: boolean;
  image: AliasItem;
  kind: "added" | "removed" | "modified";
  split_before: string | null;
  split_after: string | null;
  labels_before: ImageLabels[];
  labels_after: ImageLabels[];
}

export interface ComparisonTicket { before_key: string; after_key: string }
export interface ComparisonProgress {
  state: string; processed: number; total: number; error: string | null; result: VersionImageChanges | null;
}

export interface VersionImageChanges {
  changed_count: number; labels_changed_count: number; metadata_changed_count: number;
  labels_before: number; labels_after: number;
  images_before: number;
  images_after: number;
  added_count: number;
  removed_count: number;
  replaced_count: number;
  items: VersionImageChange[];
  next_offset: number | null;
  scanned: number;
  total_candidates: number;
}

export interface DatasetMergePreview {
  sources: Array<{ dataset_id: string; pretty_name: string; working_content_revision: number; n_assets: number;
    cvat_tasks: number }>;
  n_assets: number;
  duplicate_images: number;
  overlapping_label_tasks: number;
}

export interface DatasetMergeRequest {
  dataset_id: string;
  source_ids: string[];
  preferred_source_id: string;
  expected_revisions: Record<string, number>;
  slug: string;
  pretty_name: string;
}
