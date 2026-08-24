import type {
  ActivitySearchResponse,
  AnnotationMatchReport,
  AnnotationSetSearchRequest,
  AnnotationSetSearchResponse,
  AnnotationRowsResponse,
  CurrentUserResponse,
  DatasetCreateRequest,
  DatasetResponse,
  DatasetSearchRequest,
  DatasetSearchResponse,
  DatasetUpdateRequest,
  IngestBatchReport,
  IngestSourceCreateRequest,
  IngestSourceResponse,
  PrelabelConfigResponse,
  PrelabelConfigUpdateRequest,
  PrelabelRunResponse,
  PresignBatchResponse,
  SearchRequest,
  SearchResponse,
  StatsResponse,
  TaskInfo,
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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const apiKey = getStoredApiKey();
  const response = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(apiKey ? { "X-API-Key": apiKey } : {}),
      ...init?.headers,
    },
  });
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

// Xoá registry của dataset (annotation_sets, image_aliases, ingest_*, versions).
// KHÔNG xoá blobs/images: content-addressed, có thể dataset khác đang dùng chung.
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

export { ApiError };
