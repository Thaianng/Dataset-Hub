import type {
  ActivitySearchResponse,
  AdminUserResponse,
  AnnotationMatchReport,
  AnnotationSetSearchRequest,
  AnnotationSetSearchResponse,
  AnnotationRowsResponse,
  AnnotationSetResponse,
  AuditLogResponse,
  CurrentUserResponse,
  DatasetCreateRequest,
  DatasetMemberResponse,
  DatasetMemberUpsertRequest,
  DatasetResponse,
  DatasetSearchRequest,
  DatasetSearchResponse,
  DatasetUpdateRequest,
  IngestBatchReport,
  IngestSourceCreateRequest,
  IngestSourceItemSelectionRequest,
  IngestSourceItemSelectionResponse,
  IngestSourceItemsResponse,
  IngestSourceResponse,
  LabelStudioProjectListResponse,
  LabelStudioProjectStatusResponse,
  LabelStudioProvisionRequest,
  LabelStudioProvisionResponse,
  PiiScanItemResponse,
  PiiScanRunResponse,
  PrelabelConfigResponse,
  PrelabelConfigUpdateRequest,
  PrelabelRunResponse,
  PresignBatchResponse,
  PublishRequestResponse,
  PurgeResult,
  SearchRequest,
  SearchResponse,
  StatsResponse,
  TaskInfo,
  UserCreateRequest,
  UserCreateResponse,
  UserUpdateRequest,
  VersionCompareResponse,
  VersionManifest,
  VersionMembersResponse,
  VersionResponse,
  VersionStatsResponse,
} from "./types";

class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// Key sống trong localStorage, không phải cookie/session — không có khái
// niệm "login" thật (không backend session), chỉ là API key dán 1 lần rồi
// gắn vào mọi request qua header X-API-Key. Đọc lại mỗi request (không cache
// vào biến module) để LoginGate cập nhật key mà không cần reload trang.
const API_KEY_STORAGE_KEY = "dataset-hub-api-key";
const GET_RETRY_DELAYS_MS = [250, 500, 1000, 2000] as const;
const RETRYABLE_HTTP_STATUSES = new Set([500, 502, 503, 504]);

export function getStoredApiKey(): string | null {
  try {
    return localStorage.getItem(API_KEY_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredApiKey(key: string): void {
  localStorage.setItem(API_KEY_STORAGE_KEY, key);
}

export function clearStoredApiKey(): void {
  localStorage.removeItem(API_KEY_STORAGE_KEY);
}

function wait(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}

async function fetchGetWithRetry(path: string, init: RequestInit): Promise<Response> {
  let lastError: Error = new TypeError(`GET request was not attempted: path=${path}`);
  for (let attempt = 0; attempt <= GET_RETRY_DELAYS_MS.length; attempt += 1) {
    try {
      const response = await fetch(path, init);
      if (!RETRYABLE_HTTP_STATUSES.has(response.status) || attempt === GET_RETRY_DELAYS_MS.length) {
        return response;
      }
      lastError = new ApiError(response.status, await response.text());
    } catch (error) {
      if (!(error instanceof TypeError) || attempt === GET_RETRY_DELAYS_MS.length) throw error;
      lastError = error;
    }
    console.warn("Retrying transient GET request", {
      path,
      attempt: attempt + 1,
      error: lastError.message,
    });
    await wait(GET_RETRY_DELAYS_MS[attempt]);
  }
  throw lastError;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const apiKey = getStoredApiKey();
  const requestInit: RequestInit = {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(apiKey ? { "X-API-Key": apiKey } : {}),
      ...init?.headers,
    },
  };
  const method = (init?.method ?? "GET").toUpperCase();
  const response = method === "GET"
    ? await fetchGetWithRetry(path, requestInit)
    : await fetch(path, requestInit);
  if (!response.ok) {
    const detail = await response.text();
    throw new ApiError(response.status, detail || response.statusText);
  }
  return (await response.json()) as T;
}

export async function fetchImageThumbnail(
  contentSha256: string,
  signal: AbortSignal,
): Promise<Blob> {
  const apiKey = getStoredApiKey();
  const response = await fetch(
    `/v1/images/${encodeURIComponent(contentSha256)}/thumbnail`,
    {
      headers: apiKey ? { "X-API-Key": apiKey } : {},
      signal,
    },
  );
  if (!response.ok) {
    const detail = await response.text();
    throw new ApiError(
      response.status,
      detail || `Thumbnail request failed for image ${contentSha256}`,
    );
  }
  const contentType = response.headers.get("Content-Type") ?? "";
  if (!contentType.startsWith("image/")) {
    throw new TypeError(
      `Thumbnail response for image ${contentSha256} has invalid Content-Type: ${contentType || "missing"}`,
    );
  }
  return response.blob();
}

// ── Từ vựng nhãn ─────────────────────────────────────────────────────────────
// GET /v1/tasks. Từ vựng nằm ở bảng task_definitions nên UI không hardcode danh
// sách task — thêm task ở backend là UI thấy ngay.
export function listTasks(): Promise<TaskInfo[]> {
  return request<TaskInfo[]>("/v1/tasks");
}

// ── Danh tính người dùng hiện tại ────────────────────────────────────────────
export function getCurrentUser(): Promise<CurrentUserResponse> {
  return request<CurrentUserResponse>("/v1/me");
}

// ── Quản trị user (admin) ────────────────────────────────────────────────────
// api_key trong response chỉ hiện ĐÚNG MỘT LẦN — backend chỉ lưu hash, key mất
// là mất hẳn (xem storage_api/models.py::UserCreateResponse).
export function createUser(body: UserCreateRequest): Promise<UserCreateResponse> {
  return request<UserCreateResponse>("/v1/admin/users", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function listUsers(): Promise<AdminUserResponse[]> {
  return request<AdminUserResponse[]>("/v1/admin/users");
}

export function updateUser(
  userId: string,
  body: UserUpdateRequest,
): Promise<AdminUserResponse> {
  return request<AdminUserResponse>(`/v1/admin/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export async function deleteUser(userId: string): Promise<void> {
  const apiKey = getStoredApiKey();
  const response = await fetch(`/v1/admin/users/${encodeURIComponent(userId)}`, {
    method: "DELETE",
    headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) {
    throw new ApiError(response.status, (await response.text()) || response.statusText);
  }
}

// ── Chia sẻ dataset theo user (viewer/editor) ────────────────────────────────
// Chỉ owner của dataset hoặc admin mới gọi PUT/DELETE thành công — editor bị
// 403 dù editor đi qua mọi route sửa dataset khác (xem
// storage_api/routers/datasets.py::_require_owner_or_admin).
export function listDatasetMembers(datasetId: string): Promise<DatasetMemberResponse[]> {
  return request<DatasetMemberResponse[]>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/members`,
  );
}

export function upsertDatasetMember(
  datasetId: string,
  body: DatasetMemberUpsertRequest,
): Promise<DatasetMemberResponse> {
  return request<DatasetMemberResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/members`,
    { method: "PUT", body: JSON.stringify(body) },
  );
}

// Không dùng request<T>() vì response là 204 No Content — cùng lý do
// deleteDataset() tự gắn X-API-Key thủ công (xem comment ở đó).
export async function removeDatasetMember(datasetId: string, userId: string): Promise<void> {
  const apiKey = getStoredApiKey();
  const response = await fetch(
    `/v1/datasets/${encodeURIComponent(datasetId)}/members/${encodeURIComponent(userId)}`,
    { method: "DELETE", headers: apiKey ? { "X-API-Key": apiKey } : {} },
  );
  if (!response.ok) {
    throw new ApiError(response.status, (await response.text()) || response.statusText);
  }
}

// SEC-09/AUD-02, phạm vi tối thiểu — chỉ owner/admin xem được, cùng quyền với
// quản lý member (log này lộ ai có quyền gì trên dataset).
export function getDatasetAuditLog(
  datasetId: string,
  limit = 50,
  offset = 0,
): Promise<AuditLogResponse> {
  return request<AuditLogResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/audit-log?limit=${limit}&offset=${offset}`,
  );
}

// ── Quy trình phê duyệt publish (GOV-10), phạm vi tối thiểu ──────────────────
// PATCH status="published" trực tiếp bị backend chặn 403 — approve là con
// đường duy nhất, xem storage_api/routers/datasets.py::update_dataset.
export function createPublishRequest(datasetId: string): Promise<PublishRequestResponse> {
  return request<PublishRequestResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/publish-requests`,
    { method: "POST", body: JSON.stringify({}) },
  );
}

export function listPublishRequests(datasetId: string): Promise<PublishRequestResponse[]> {
  return request<PublishRequestResponse[]>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/publish-requests`,
  );
}

export function reviewPublishRequest(
  datasetId: string,
  requestId: string,
  approve: boolean,
  note: string,
): Promise<PublishRequestResponse> {
  const action = approve ? "approve" : "reject";
  return request<PublishRequestResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/publish-requests/${encodeURIComponent(requestId)}/${action}`,
    { method: "POST", body: JSON.stringify({ note }) },
  );
}

// ── Cấu hình provider prelabel (admin) ───────────────────────────────────────
export function getPrelabelConfig(): Promise<PrelabelConfigResponse> {
  return request<PrelabelConfigResponse>("/v1/admin/prelabel-config");
}

export function updatePrelabelConfig(
  body: PrelabelConfigUpdateRequest,
): Promise<PrelabelConfigResponse> {
  return request<PrelabelConfigResponse>("/v1/admin/prelabel-config", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

// ── Registry bộ dữ liệu ──────────────────────────────────────────────────────
export function searchDatasets(body: DatasetSearchRequest): Promise<DatasetSearchResponse> {
  return request<DatasetSearchResponse>("/v1/datasets/search", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function createDataset(body: DatasetCreateRequest): Promise<DatasetResponse> {
  return request<DatasetResponse>("/v1/datasets", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getDataset(datasetId: string): Promise<DatasetResponse> {
  return request<DatasetResponse>(`/v1/datasets/${encodeURIComponent(datasetId)}`);
}

// Xoá các project Label Studio đã ánh xạ rồi xoá registry của dataset
// (annotation_sets, image_aliases, ingest_*, versions). KHÔNG xoá blobs/images
// nếu dataset khác vẫn dùng chung nội dung content-addressed đó.
// Không dùng request<T>() vì response là 204 No Content (không có JSON để parse),
// nhưng vẫn phải tự gắn X-API-Key — thiếu nó luôn 401 dù key đã đăng nhập đúng
// (bug thật đã xảy ra: request<T>() là nơi DUY NHẤT tự gắn header này).
export async function deleteDataset(datasetId: string): Promise<void> {
  const apiKey = getStoredApiKey();
  const response = await fetch(`/v1/datasets/${encodeURIComponent(datasetId)}`, {
    method: "DELETE",
    headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) {
    throw new ApiError(response.status, (await response.text()) || response.statusText);
  }
}

// Chỉ field có trong `body` mới bị đổi (backend dùng exclude_unset) — không
// gửi field nghĩa là giữ nguyên, không phải xoá.
export function updateDataset(
  datasetId: string,
  body: DatasetUpdateRequest,
): Promise<DatasetResponse> {
  return request<DatasetResponse>(`/v1/datasets/${encodeURIComponent(datasetId)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

// Soft delete: ẩn khỏi searchDatasets() mặc định, khôi phục được trong 7 ngày.
export function trashDataset(datasetId: string): Promise<DatasetResponse> {
  return request<DatasetResponse>(`/v1/datasets/${encodeURIComponent(datasetId)}/trash`, {
    method: "POST",
  });
}

export function restoreDataset(datasetId: string): Promise<DatasetResponse> {
  return request<DatasetResponse>(`/v1/datasets/${encodeURIComponent(datasetId)}/restore`, {
    method: "POST",
  });
}

// Hoàn tất một dataset đã ở Trash: xoá project Label Studio, registry và blob
// mồ côi. Server tự kiểm delete_at đã qua chưa (409 nếu chưa) — không tin
// frontend disable nút là đủ.
export function purgeDataset(datasetId: string): Promise<PurgeResult> {
  return request<PurgeResult>(`/v1/datasets/${encodeURIComponent(datasetId)}/purge`, {
    method: "POST",
  });
}

// ── Upload từ trình duyệt ────────────────────────────────────────────────────
// Hai pha: xin presigned URL rồi PUT thẳng lên S3 (byte KHÔNG đi qua storage-api),
// sau đó commit danh sách landing key. Server tự hash và probe.
export function presignUploads(
  datasetId: string,
  sourceSystem: string,
  names: string[],
  kind: "uploads" | "annotations" = "uploads",
): Promise<PresignBatchResponse> {
  return request<PresignBatchResponse>(`/v1/${kind}/presign`, {
    method: "POST",
    body: JSON.stringify({
      dataset_id: datasetId,
      source_system: sourceSystem,
      items: names.map((original_name) => ({ original_name })),
    }),
  });
}

/**
 * POST /v1/uploads/direct — byte đi qua storage-api rồi mới vào landing.
 *
 * Không dùng presigned PUT ở trình duyệt vì PUT cross-origin cần CORS trên
 * bucket, mà `vtsai-datalake` dùng chung với hệ khác và `PutBucketCors` ghi đè
 * toàn bộ cấu hình CORS. Đường presign vẫn dành cho CLI.
 */
export async function uploadDirect(
  datasetId: string,
  sourceSystem: string,
  files: File[],
  expandArchives = false,
): Promise<PresignBatchResponse> {
  const form = new FormData();
  form.append("dataset_id", datasetId);
  form.append("source_system", sourceSystem);
  form.append("expand_archives", String(expandArchives));
  for (const file of files) {
    // webkitRelativePath giữ cấu trúc thư mục khi người dùng chọn cả folder —
    // đó là thứ để khớp nhãn về sau (COCO ghi "train/cls0/img0.png").
    const relative = (file as File & { webkitRelativePath?: string }).webkitRelativePath;
    form.append("files", file, relative || file.name);
  }
  // Không set Content-Type: trình duyệt phải tự sinh boundary của multipart.
  // Tự gắn X-API-Key vì đây không đi qua request<T>() — cùng lỗi từng xảy ra
  // với deleteDataset(): thiếu header này luôn 401 dù key đăng nhập đúng.
  const apiKey = getStoredApiKey();
  const response = await fetch("/v1/uploads/direct", {
    method: "POST",
    body: form,
    headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) {
    throw new ApiError(response.status, (await response.text()) || response.statusText);
  }
  return (await response.json()) as PresignBatchResponse;
}

// ── Nguồn ingest xa: NiFi kéo, byte không đi qua storage-api ───────────────────
// Dùng cho link người dùng dán vào (S3 prefix, URL trực tiếp, dataset Hugging
// Face). API chỉ liệt kê nguồn thành từng item; NiFi poll và tải byte — xem
// storage_api/sources.py và scripts/bootstrap_nifi.py.
export function registerSource(
  datasetId: string,
  body: IngestSourceCreateRequest,
): Promise<IngestSourceResponse> {
  return request<IngestSourceResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/sources`,
    { method: "POST", body: JSON.stringify(body) },
  );
}

export function listSources(datasetId: string): Promise<IngestSourceResponse[]> {
  return request<IngestSourceResponse[]>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/sources`,
  );
}

// ── Màn duyệt file: xem nguồn có gì, bỏ bớt, rồi mới cho NiFi chạy ───────────
// Danh sách này KHÔNG phải kết quả quét lại nguồn — server đã liệt kê xong
// ngay lúc đăng ký (storage_api/sources.py::expand_source) nên đây chỉ là đọc
// DB, gọi lại bao nhiêu lần cũng rẻ.
export function listSourceItems(
  datasetId: string,
  sourceId: string,
  params: { limit?: number; offset?: number; only?: "all" | "selected" | "excluded" | "quarantined" } = {},
): Promise<IngestSourceItemsResponse> {
  const query = new URLSearchParams();
  if (params.limit !== undefined) query.set("limit", String(params.limit));
  if (params.offset !== undefined) query.set("offset", String(params.offset));
  if (params.only !== undefined) query.set("only", params.only);
  const suffix = query.toString() === "" ? "" : `?${query}`;
  return request<IngestSourceItemsResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/sources/${encodeURIComponent(sourceId)}/items${suffix}`,
  );
}

export function updateSourceItemSelection(
  datasetId: string,
  sourceId: string,
  body: IngestSourceItemSelectionRequest,
): Promise<IngestSourceItemSelectionResponse> {
  return request<IngestSourceItemSelectionResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/sources/${encodeURIComponent(sourceId)}/items`,
    { method: "PATCH", body: JSON.stringify(body) },
  );
}

// Bỏ hẳn một nguồn CHƯA bắt đầu. Khác /cancel (dừng nguồn đang chạy, giữ lại
// dòng 'failed' làm dấu vết): nguồn 'pending' chưa kéo byte nào nên không có
// gì để ghi sổ — xoá hẳn.
//
// Không dùng request<T>() vì response là 204 No Content: helper đó luôn gọi
// response.json() và sẽ ném SyntaxError trên body rỗng. Cùng lý do với
// deleteDataset() ở trên — và vẫn phải tự gắn X-API-Key.
export async function discardSource(datasetId: string, sourceId: string): Promise<void> {
  const apiKey = getStoredApiKey();
  const response = await fetch(
    `/v1/datasets/${encodeURIComponent(datasetId)}/sources/${encodeURIComponent(sourceId)}`,
    { method: "DELETE", headers: apiKey ? { "X-API-Key": apiKey } : {} },
  );
  if (!response.ok) {
    throw new ApiError(response.status, (await response.text()) || response.statusText);
  }
}

// Một chiều: không có đường quay lại 'pending'. Sau lệnh này NiFi nhận việc ở
// lượt poll kế tiếp (≤30 giây) và chỉ /cancel mới dừng được.
export function startSource(
  datasetId: string,
  sourceId: string,
): Promise<IngestSourceResponse> {
  return request<IngestSourceResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/sources/${encodeURIComponent(sourceId)}/start`,
    { method: "POST" },
  );
}

// ── Prelabel: chạy IDP-Prelabel-Pipeline hàng loạt trên ảnh dataset ────────────
export function startPrelabelRun(
  datasetId: string,
  createdBy: string,
): Promise<PrelabelRunResponse> {
  return request<PrelabelRunResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/prelabel/run`,
    { method: "POST", body: JSON.stringify({ created_by: createdBy }) },
  );
}

export function listPrelabelRuns(datasetId: string): Promise<PrelabelRunResponse[]> {
  return request<PrelabelRunResponse[]>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/prelabel/runs`,
  );
}

export function getPrelabelRun(runId: string): Promise<PrelabelRunResponse> {
  return request<PrelabelRunResponse>(`/v1/prelabel/runs/${encodeURIComponent(runId)}`);
}

export function cancelPrelabelRun(runId: string): Promise<PrelabelRunResponse> {
  return request<PrelabelRunResponse>(
    `/v1/prelabel/runs/${encodeURIComponent(runId)}/cancel`,
    { method: "POST" },
  );
}

// ── PII scan: quét toàn bộ ảnh dataset qua vision LLM tìm PII (SEC-07) ────────
export function startPiiScanRun(datasetId: string): Promise<PiiScanRunResponse> {
  return request<PiiScanRunResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/pii-scan/run`,
    { method: "POST", body: JSON.stringify({}) },
  );
}

export function listPiiScanRuns(datasetId: string): Promise<PiiScanRunResponse[]> {
  return request<PiiScanRunResponse[]>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/pii-scan/runs`,
  );
}

export function getPiiScanRun(runId: string): Promise<PiiScanRunResponse> {
  return request<PiiScanRunResponse>(`/v1/pii-scan/runs/${encodeURIComponent(runId)}`);
}

export function listPiiScanItems(runId: string): Promise<PiiScanItemResponse[]> {
  return request<PiiScanItemResponse[]>(`/v1/pii-scan/runs/${encodeURIComponent(runId)}/items`);
}

export function cancelPiiScanRun(runId: string): Promise<PiiScanRunResponse> {
  return request<PiiScanRunResponse>(
    `/v1/pii-scan/runs/${encodeURIComponent(runId)}/cancel`,
    { method: "POST" },
  );
}

export function commitIngest(body: {
  batch_id: string;
  dataset_id: string;
  source_system: string;
  items: { landing_key: string; original_name: string; original_path?: string | null }[];
}): Promise<IngestBatchReport> {
  return request<IngestBatchReport>("/v1/ingest/commit", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** Kiểm nhãn có khớp bộ data không, TRƯỚC khi commit. Không ghi gì. */
export function validateAnnotation(body: {
  dataset_id: string;
  task: string;
  annotation_format: string;
  landing_key: string;
  original_name: string;
}): Promise<AnnotationMatchReport> {
  return request<AnnotationMatchReport>("/v1/annotations/validate", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function commitAnnotation(body: Record<string, unknown>): Promise<{
  annotation_set_id: string;
  asset_reference_count: number;
}> {
  return request<{ annotation_set_id: string; asset_reference_count: number }>(
    "/v1/annotations/commit",
    { method: "POST", body: JSON.stringify(body) },
  );
}

// Đã nối API thật — /v1/assets/search tồn tại trong storage_api/app.py.
export function searchAssets(body: SearchRequest): Promise<SearchResponse> {
  return request<SearchResponse>("/v1/assets/search", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// Đã nối API thật — /v1/annotation-sets/search.
export function searchAnnotationSets(
  body: AnnotationSetSearchRequest,
): Promise<AnnotationSetSearchResponse> {
  return request<AnnotationSetSearchResponse>("/v1/annotation-sets/search", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function reviewAnnotationSet(
  annotationSetId: string,
  decision: "accepted" | "rejected",
): Promise<AnnotationSetResponse> {
  return request<AnnotationSetResponse>(
    `/v1/annotation-sets/${encodeURIComponent(annotationSetId)}/review`,
    { method: "PATCH", body: JSON.stringify({ decision }) },
  );
}

export function searchAnnotationRows(body: {
  dataset_id: string;
  task: string;
  annotation_format: string;
  limit: number;
}): Promise<AnnotationRowsResponse> {
  return request<AnnotationRowsResponse>("/v1/annotation-rows/search", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function searchVersionAnnotationRows(
  datasetId: string,
  datasetVersion: string,
  body: {
    task: string;
    annotation_format: string;
    split: "train" | "val" | "test" | null;
    limit: number;
  },
): Promise<AnnotationRowsResponse> {
  return request<AnnotationRowsResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(datasetVersion)}/annotation-rows/search`,
    { method: "POST", body: JSON.stringify(body) },
  );
}

// Version của một dataset, tra theo UUID. Dùng cái này thay cho listVersions():
// slug kiểu `vtsai/road-signs` chứa dấu `/` nên không truyền được qua path param.
export function listDatasetVersions(datasetId: string): Promise<VersionResponse[]> {
  return request<VersionResponse[]>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions`,
  );
}

export function getDatasetVersionStats(
  datasetId: string,
  datasetVersion: string,
): Promise<VersionStatsResponse> {
  return request<VersionStatsResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(datasetVersion)}/stats`,
  );
}

// GET /v1/versions/{dataset_name} — khoá theo TÊN dataset (string), không phải
// dataset_id (UUID). Backend đã có cột dataset_versions.dataset_id nối hai hệ
// định danh, nhưng endpoint này vẫn tra theo tên nên UI truyền `slug` xuống.
export function listVersions(datasetName: string): Promise<VersionResponse[]> {
  return request<VersionResponse[]>(`/v1/versions/${encodeURIComponent(datasetName)}`);
}

export function getVersion(
  datasetName: string,
  datasetVersion: string,
): Promise<VersionResponse> {
  return request<VersionResponse>(
    `/v1/versions/${encodeURIComponent(datasetName)}/${encodeURIComponent(datasetVersion)}`,
  );
}

// Đã nối API thật — GET /v1/stats (toàn cục, không lọc theo dataset).
export function getStats(): Promise<StatsResponse> {
  return request<StatsResponse>("/v1/stats");
}

// Đóng băng một version mới. Backend đã có sẵn (POST /v1/versions) từ trước
// nhưng chưa có hàm gọi ở đây — UI freeze chưa từng được nối.
//
// `created_by` ở đây (và ở restoreVersion/startPrelabelRun/commitAnnotation/
// registerSource) là giá trị BẮT BUỘC của model nhưng KHÔNG quyết định gì:
// server ghi đè bằng display_name của chính API key này
// (storage_api/deps.py::stamp_creator). UI vẫn điền tên user đang đăng nhập để
// hai bên khớp nhau, không phải để tự khai mình là ai.
export function freezeVersion(body: {
  dataset_name: string;
  dataset_version: string;
  dataset_id: string;
  created_by: string;
  selector: { dataset_id: string } & Record<string, unknown>;
  split?: Record<string, number>;
}): Promise<VersionResponse> {
  return request<VersionResponse>("/v1/versions", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function restoreVersion(
  datasetId: string,
  sourceVersion: string,
  body: { dataset_version: string; created_by: string },
): Promise<VersionResponse> {
  return request<VersionResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(sourceVersion)}/restore`,
    { method: "POST", body: JSON.stringify(body) },
  );
}

// Đọc lại ĐÚNG partition Iceberg đã ghi lúc freeze — không phải trạng thái
// sống hiện tại. Dùng khi versionContext trỏ vào 1 version cụ thể (không
// phải "live").
export function getVersionMembers(
  datasetId: string,
  datasetVersion: string,
  params: { cursor?: number | null; limit?: number; split?: "train" | "val" | "test" } = {},
): Promise<VersionMembersResponse> {
  const query = new URLSearchParams();
  if (params.cursor != null) query.set("cursor", String(params.cursor));
  if (params.limit != null) query.set("limit", String(params.limit));
  if (params.split != null) query.set("split", params.split);
  const qs = query.toString();
  return request<VersionMembersResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(datasetVersion)}/members` +
      (qs ? `?${qs}` : ""),
  );
}

// manifest.json nguyên văn — annotation_sets_snapshot tại thời điểm freeze.
export function getVersionManifest(
  datasetId: string,
  datasetVersion: string,
): Promise<VersionManifest> {
  return request<VersionManifest>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(datasetVersion)}/manifest`,
  );
}

export function compareVersions(
  datasetId: string,
  versionA: string,
  versionB: string,
): Promise<VersionCompareResponse> {
  const query = new URLSearchParams({ a: versionA, b: versionB });
  return request<VersionCompareResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions/compare?${query.toString()}`,
  );
}

export function getDatasetActivity(
  datasetId: string,
  params: { limit?: number; offset?: number } = {},
): Promise<ActivitySearchResponse> {
  const query = new URLSearchParams();
  if (params.limit != null) query.set("limit", String(params.limit));
  if (params.offset != null) query.set("offset", String(params.offset));
  const qs = query.toString();
  return request<ActivitySearchResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/activity` + (qs ? `?${qs}` : ""),
  );
}

// ── Label Studio ────────────────────────────────────────────────────────────
// `created_by` KHÔNG có trong body nào dưới đây: server lấy người thực hiện
// từ chính API key đã xác thực, client không tự khai mình là ai.
export function provisionLabelStudio(
  datasetId: string,
  body: LabelStudioProvisionRequest,
): Promise<LabelStudioProvisionResponse> {
  return request<LabelStudioProvisionResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/labelstudio/provision`,
    { method: "POST", body: JSON.stringify(body) },
  );
}

export function listLabelStudioProjects(
  datasetId: string,
  task?: string,
): Promise<LabelStudioProjectListResponse> {
  const query = task ? `?task=${encodeURIComponent(task)}` : "";
  return request<LabelStudioProjectListResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/labelstudio/projects${query}`,
  );
}

export function getLabelStudioProjectStatus(
  projectId: number,
): Promise<LabelStudioProjectStatusResponse> {
  return request<LabelStudioProjectStatusResponse>(
    `/v1/labelstudio/projects/${projectId}/status`,
  );
}

export { ApiError };
