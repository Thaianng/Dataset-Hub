import { formatMessage, translate } from "i18n";
import type { ModelVersionCatalog } from "./training-model-versions";
import { ApiError, responseErrorDetail } from "./errors";
import type {
  DatasetExportStatus, DatasetMergePreview, DatasetMergeRequest, AliasItem, DatasetLinks, ComparisonTicket,
  ComparisonProgress, WorkingState, VersionImageChanges,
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
  PiiScanItemResponse,
  PiiScanRunResponse,
  PrelabelRunResponse,
  PrelabelFailuresResponse,
  PrelabelResultsResponse,
  PrelabelEndpointConfig,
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
  UploadSessionResponse,
  VersionCompareResponse,
  VersionManifest,
  VersionMembersResponse,
  VersionResponse,
  VersionStatsResponse,
} from "./types";

export type ScriptTrainingRequest = { filename: string; content: string; working_directory: string; data_root: string;
  gpu_devices: number[]; environment: Record<string, string> };
export type SyncedTrainingDataset = { directory: string; dataset_id: string; version: string; fingerprint: string;
  generation: number; images: number; uploaded_files: number; reused: boolean };
export type TrainingSyncReport = { state: "running" | "succeeded" | "failed"; datasets: SyncedTrainingDataset[];
  error: string | null };
export type ScriptTrainingRun = { id: string; filename: string; created_at: string; working_directory: string;
  data_root: string;
  gpu_devices: number[]; phase: "starting" | "training" | "finished" | "failed" | "stopped";
  sync_running: boolean; sync: TrainingSyncReport | null; sync_log: string; launch_error: string | null };
export function startScriptTraining(body: ScriptTrainingRequest): Promise<{ run: string; state: string }> {
  return request("/v1/training/scripts", { method: "POST", body: JSON.stringify(body) });
}
export function getScriptTrainingRuns(): Promise<ScriptTrainingRun[]> { return request("/v1/training/scripts"); }
export function retryTrainingSync(id: string): Promise<{ state: string }> {
  return request(`/v1/training/scripts/${encodeURIComponent(id)}/sync`, { method: "POST" });
}
export type InspectedScriptPath = { kind: "working_directory" | "data_root" | "model" | "output" |
   "environment_file" | "virtual_environment" | "train_dataset" | "val_dataset";
name: string; expression: string; path: string | null; status: "declared" | "unresolved" | "directory" | "file" |
     "missing"; line: number | null };
export type ScriptInspection = { working_directory: string; data_root: string | null; data_root_valid: boolean;
  paths: InspectedScriptPath[]; notes: string[] };
export function inspectTrainingScript(body: { filename: string; content: string; working_directory: string | null;
  data_root: string | null; environment: Record<string, string> }): Promise<ScriptInspection> {
  return request("/v1/training/scripts/inspect", { method: "POST", body: JSON.stringify(body) });
}

export type TrainingSource = { dataset_id: string; version: string; take_percent: number; train: number; val:
number; test: number };
export type TrainingDraft = { name: string; sources: TrainingSource[]; recipe: string; seed: number; gpu_count:
number; yaml_config: string;
layout_prompt: string; kie_prompt: string; task?: string | null; base_model?: string; model_repository?: string;
publish_to_ivp?: boolean; evaluation_max_new_tokens?: number };
export type TrainingDefaults = { layout_prompt: string; kie_prompt: string; detection_prompt: string;
  text_detection_prompt: string };
export function getTrainingDefaults(): Promise<TrainingDefaults> { return request("/v1/training/defaults"); }
export type TrainingPlan = { id: string; created_at: string; workspace: string; status: "draft"; config: { model?:
string }; draft: TrainingDraft; prepare_started_at?: string | null;
sources: Array<TrainingSource & { content_digest: string; members_snapshot_id: string; member_count: number }> };
export type TrainingConnection = { id: string; name: string; owner_name: string; template_name: string;
  latest_build: { status: string } };
export function getTrainingConnection(): Promise<TrainingConnection> { return request("/v1/training/connection"); }
export type GpuProcess = { pid: number; name: string; memory_mib: number; uptime_seconds: number | null; folder:
   string | null };
export type GpuCard = { index: number; uuid: string; name: string; memory_used_mib: number; memory_total_mib: number;
  utilization_percent: number | null; memory_utilization_percent: number | null; temperature_c: number | null;
  power_w: number | null; power_limit_w: number | null; processes: GpuProcess[]; free: boolean; reserved: boolean };
export type GpuStatus = { workspace: string; collected_at: string; gpus: GpuCard[]; free_count: number };
export function getTrainingGpus(): Promise<GpuStatus> { return request("/v1/training/gpus"); }
export type PrepareStatus = { state: "none" | "queued" | "running" | "succeeded" | "failed"; step: string | null;
  updated_at: string | null; data_bytes: number | null; log_tail: string; started_by: string | null; started_at:
     string | null };
export function getPrepareStatus(planId: string): Promise<PrepareStatus> {
  return request(`/v1/training/plans/${planId}/prepare`);
}
export function startPrepare(planId: string): Promise<PrepareStatus> {
  return request(`/v1/training/plans/${planId}/prepare`, { method: "POST" });
}
export type RunPhase = "waiting_data" | "starting" | "training" | "evaluating" | "finished" | "failed" | "stopped";
export type TrainLaunch = { run: string; outcome: "started" | "waiting_data" };
export function startTraining(planId: string): Promise<TrainLaunch> {
  return request(`/v1/training/plans/${planId}/train`, { method: "POST" });
}
export type TrainingRun = { name: string; plan_name: string | null; updated_at: string; phase: RunPhase; running:
boolean;
step: number | null; max_steps: number | null };
export type MetricPoint = { step: number; epoch: number | null; loss: number | null; eval_loss: number | null;
  token_acc: number | null; eval_token_acc: number | null; learning_rate: number | null; grad_norm: number | null;
  memory_gib: number | null };
export type RunMetrics = { name: string; phase: RunPhase; running: boolean; exit_code: number | null; step: number |
   null; max_steps: number | null;
elapsed: string | null; remaining: string | null; devices: string | null; config: Record<string, unknown>;
sources: TrainingSource[]; artifact_directory: string; points: MetricPoint[]; best_checkpoint: string | null;
last_checkpoint: string | null; log_tail: string };
export function stopTrainingRun(name: string): Promise<{ outcome: "stopped" | "cancelled" }> {
  return request(`/v1/training/runs/${encodeURIComponent(name)}/stop`, { method: "POST" });
}
export function getTrainingRuns(): Promise<TrainingRun[]> { return request("/v1/training/runs"); }
export function getTrainingModelVersions(): Promise<ModelVersionCatalog> {
  return request("/v1/training/model-versions");
}
export function deleteTrainingRun(name: string): Promise<{ run: string; state: "deleted" }> {
  return request(`/v1/training/runs/${encodeURIComponent(name)}`, { method: "DELETE" });
}
export function getTrainingRunMetrics(name: string): Promise<RunMetrics> {
  return request(`/v1/training/runs/${encodeURIComponent(name)}/metrics`);
}
export function getTrainingPlans(): Promise<TrainingPlan[]> { return request("/v1/training/plans"); }
export function createTrainingPlan(body: TrainingDraft): Promise<TrainingPlan> {
  return request("/v1/training/plans", { method: "POST", body: JSON.stringify(body) });
}

export type ModelPublication = {
  id: string; run_name: string; repository: string;
  state: "waiting_training" | "exporting" | "uploading" | "uploaded" | "ready" | "released" | "failed" | "removed";
  checkpoint: string | null; revision_id: string | null; deployment_id: string | null;
  verified_at: string | null; released_at: string | null; error: string | null;
};
export type IvpRevision = { id: string; repository: string; revision_id: string; status: string;
  manifest: { file_count: number; total_size: number } };
export type IvpRepository = { repository: string; revisions: IvpRevision[] };
export type IvpDeployment = { id: string; deployment_name: string; model_version_id: string; model_repository:
   string | null;
model_revision: string | null; status: string; openai_compatible: boolean };
export type DeploymentResources = { cpu_request: number; cpu_limit: number; memory_request: number; memory_limit:
number;
gpu_type: string | null; gpu_profile: string; gpu_limit: number | null };
export type IvpTemplate = DeploymentResources & { id: string; name: string; openai_compatible: boolean; replicas:
number };
export type IvpClusterResources = { cpu: number; memory: number; gpuDetail: Record<string, Record<string, number>> };
export type IvpCluster = { id: string; name: string; cluster_url: string; is_active: boolean;
  total_resources: IvpClusterResources | null; used_resources: IvpClusterResources | null };
export type DeployRequest = DeploymentResources & { repository: string; revision_id: string; cluster_id: string;
  template_id: string; name: string };
export type InferTask = "question-answering" | "object-detection" | "text-detection" | "document-layout";
export type PredictedRegion = { label: string; bbox_2d: [number, number, number, number]; text: string | null };
export type InferResult = { text: string; elapsed_ms: number; regions: PredictedRegion[]; truncated?: boolean;
  request_elapsed_ms?: number; client_prepare_ms?: number; timings?: {
    prepare_ms: number; endpoint_ms: number; parse_ms: number; storage_ms: number; queue_ms: number;
  } | null };
export type EvaluationSuite = { name: string; samples: number; invalid_predictions: number; exact_match: number;
  cer: number | null;
  detection_precision_075: number | null; detection_recall_075: number | null; detection_f1_075: number | null };
export type EvaluationReport = { run_name: string; state: "running" | "succeeded" | "failed"; checkpoint: string | null;
  started_at: string; completed_at: string | null; test_sha256: string; samples: number; train_samples: number;
  val_samples: number; suites: EvaluationSuite[]; error: string | null };
export function getTrainingEvaluations(): Promise<EvaluationReport[]> { return request("/v1/training/evaluations"); }
export function evaluateTrainingRun(name: string): Promise<{ run: string; state: string }> {
  return request(`/v1/training/runs/${encodeURIComponent(name)}/evaluate`, { method: "POST" });
}
export function getIvpConnection(): Promise<{ username: string; permissions: string[] }> {
  return request("/v1/mlops/connection");
}
export function getModelPublications(): Promise<ModelPublication[]> { return request("/v1/mlops/publications"); }
export function getIvpModels(): Promise<IvpRepository[]> { return request("/v1/mlops/models"); }
export function getIvpDeployments(): Promise<IvpDeployment[]> { return request("/v1/mlops/deployments"); }
export async function deleteIvpDeployment(id: string): Promise<void> {
  return deleteIvpResource(`/v1/mlops/deployments/${encodeURIComponent(id)}`);
}
export function deleteIvpRepository(repository: string): Promise<void> {
  return deleteIvpResource(`/v1/mlops/models/${repository.split("/").map(encodeURIComponent).join("/")}`);
}
export function deleteIvpRevision(repository: string, revision: string): Promise<void> {
  return deleteIvpResource(`/v1/mlops/models/${repository.split("/").map(encodeURIComponent).join(
    "/")}/revisions/${encodeURIComponent(revision)}`);
}
async function deleteIvpResource(path: string): Promise<void> {
  const apiKey = getStoredApiKey();
  const response = await hubFetch(path, {
    method: "DELETE", headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
  }
}
export function getIvpTemplates(): Promise<IvpTemplate[]> { return request("/v1/mlops/templates"); }
export function getIvpClusters(): Promise<IvpCluster[]> { return request("/v1/mlops/clusters"); }
export function publishTrainingRun(name: string, repository: string, checkpoint: string): Promise<ModelPublication> {
  return request(`/v1/training/runs/${encodeURIComponent(name)}/publish`, {
    method: "POST",
    body: JSON.stringify({ repository, checkpoint }),
  });
}
export function releaseTrainingCheckpoint(name: string): Promise<ModelPublication> {
  return request(`/v1/training/runs/${encodeURIComponent(name)}/release`, { method: "POST" });
}
export function deployIvpModel(body: DeployRequest): Promise<IvpDeployment> {
  return request("/v1/mlops/deployments", { method: "POST", body: JSON.stringify(body) });
}
export function startIvpDeployment(id: string): Promise<IvpDeployment> {
  return request(`/v1/mlops/deployments/${encodeURIComponent(id)}/start`, { method: "PATCH" });
}
export function stopIvpDeployment(id: string): Promise<IvpDeployment> {
  return request(`/v1/mlops/deployments/${encodeURIComponent(id)}/stop`, { method: "PATCH" });
}
export type InferBody = { task: InferTask; prompt: string; image: string | null; max_tokens: number; temperature:
number };
export function inferIvpModel(id: string, body: InferBody): Promise<InferResult> {
  return request(`/v1/mlops/deployments/${encodeURIComponent(id)}/infer`, {
    method: "POST",
    body:
     JSON.stringify(body),
  });
}
export type InferEndpoint = { name: string; url: string; model: string; task: InferTask | null; prompt: string |
   null; max_tokens: number | null };
export function getInferEndpoints(): Promise<InferEndpoint[]> { return request("/v1/mlops/endpoints"); }
export async function inferEndpoint(body: InferBody & { preset: string | null; url: string | null; model: string | null;
  api_key: string | null }): Promise<InferResult> {
  const started = performance.now();
  const result = await request<InferResult>("/v1/mlops/infer", { method: "POST", body: JSON.stringify(body) });
  return { ...result, request_elapsed_ms: Math.round(performance.now() - started) };
}
export type InferRunTask = Exclude<InferTask, "question-answering">;
export type InferRun = {
  run_id: string; dataset_id: string; status: "running" | "merging" | "done" | "failed" | "cancelled"; preset:
     string | null;
  endpoint_url: string; model: string; task: InferRunTask; max_tokens: number; n_total: number; n_done: number;
  n_failed: number;
  n_truncated: number; n_verified: number; n_saved: number; annotation_set_id: string | null; verified_set_id:
     string | null;
  sync_error: string | null; error_msg: string | null; created_by: string; created_at: string; updated_at: string;
};
export type InferReviewStatus = "new" | "edited" | "verified" | "removed";
export type InferRunItem = {
  content_sha256: string; original_name: string; width: number; height: number; status: "pending" | "claimed" |
     "done" | "failed";
  truncated: boolean; elapsed_ms: number | null; error_msg: string | null; n_regions: number | null;
  review_status: InferReviewStatus; edited: boolean; saved: boolean;
};
export type InferRunItemResult = InferRunItem & { raw_text: string | null; regions: PredictedRegion[] | null;
  edited_regions: PredictedRegion[] | null };
export function createInferRun(body: { dataset_id: string; preset: string | null; url: string | null; model:
   string | null;
task: InferRunTask; prompt: string; max_tokens: number; content_sha256s?: string[] }): Promise<InferRun> {
  return request("/v1/mlops/infer-runs", { method: "POST", body: JSON.stringify(body) });
}
export function listInferRuns(datasetId: string, signal: AbortSignal): Promise<InferRun[]> {
  return request(`/v1/mlops/infer-runs?dataset_id=${encodeURIComponent(datasetId)}`, { signal });
}
export function getInferRun(runId: string, signal: AbortSignal): Promise<InferRun & { items: InferRunItem[] }> {
  return request(`/v1/mlops/infer-runs/${encodeURIComponent(runId)}`, { signal });
}
export function getInferRunItem(runId: string, hash: string, signal: AbortSignal): Promise<InferRunItemResult> {
  return request(`/v1/mlops/infer-runs/${encodeURIComponent(runId)}/items/${encodeURIComponent(hash)}`, { signal });
}
export function prioritizeInferRunItem(runId: string, hash: string): Promise<void> {
  return request(`/v1/mlops/infer-runs/${encodeURIComponent(runId)}/items/${encodeURIComponent(hash)}/prioritize`, { method: "POST" });
}
// Edited blocks, a return to the model's blocks, and/or a review decision; verified images are saved into the dataset.
export function reviewInferRunItem(runId: string, hash: string,
  body: { regions?: PredictedRegion[]; revert?: boolean; review_status?: InferReviewStatus }):
Promise<InferRunItemResult> {
  return request(`/v1/mlops/infer-runs/${encodeURIComponent(runId)}/items/${encodeURIComponent(hash)}`, {
    method:
     "PATCH",
    body: JSON.stringify(body),
  });
}
export function retryInferRunItem(runId: string, hash: string): Promise<void> {
  return request(`/v1/mlops/infer-runs/${encodeURIComponent(runId)}/items/${encodeURIComponent(hash)}/retry`, { method: "POST" });
}
export function cancelInferRun(runId: string): Promise<void> {
  return request(`/v1/mlops/infer-runs/${encodeURIComponent(runId)}/cancel`, { method: "POST" });
}
// One PDF page rendered at 200 dpi for the single test on the Infer page; the server keeps nothing.
// The playground keeps a PDF on the server for a few hours and reads its pages one by one; nothing reaches a dataset.
export type PlaygroundPdf = { id: string; name: string; n_pages: number };
export async function keepPlaygroundPdf(file: File): Promise<PlaygroundPdf> {
  const form = new FormData();
  form.append("file", file, file.name);
  const apiKey = getStoredApiKey();
  const response = await hubFetch("/v1/mlops/playground/pdf", {
    method: "POST",
    body: form,
    headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) throw new ApiError(response.status, await responseErrorMessage(response));
  return response.json();
}
/** A page as PNG at `dpi` (what the model gets), or a JPEG thumbnail of `width` pixels. */
export async function getPlaygroundPage(id: string, page: number, width?: number, dpi?: number): Promise<Blob> {
  const apiKey = getStoredApiKey();
  const query = width ? `?width=${width}` : dpi ? `?dpi=${dpi}` : "";
  const response = await hubFetch(`/v1/mlops/playground/pdf/${id}/pages/${page}${query}`, {
    method: "GET",
    headers:
     apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) throw new ApiError(response.status, await responseErrorMessage(response));
  return response.blob();
}
// A PDF already landed through uploadDirect: the server renders each page at `dpi` (default 200) and commits it
// as an image.
export function splitPdf(body: { dataset_id: string; source_system: string; landing_key: string; original_name:
string; created_by: string; dpi?: number }):
Promise<{ n_pages: number; n_images_committed: number; n_images_quarantined: number; content_sha256s: string[] }> {
  return request("/v1/ingest/pdf-split", { method: "POST", body: JSON.stringify(body) });
}
export function getImageUrl(hash: string, signal: AbortSignal): Promise<{ url: string }> {
  return request(`/v1/images/${encodeURIComponent(hash)}`, { signal });
}

export type StudioResult = {
  state: "building" | "failed" | "ready";
  error: string | null;
  columns: string[];
  rows: Array<Array<string | number | boolean | null>>;
  images: AliasItem[];
  truncated: boolean;
  elapsed_ms: number;
  index_key: string;
};

export function queryDataStudio(datasetId: string, version: string | null, sql: string, signal: AbortSignal):
Promise<StudioResult> {
  return request(`/v1/datasets/${datasetId}/studio/query`, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version, sql }),
  });
}

// Key sống trong localStorage, không phải cookie/session — không có khái
// niệm "login" thật (không backend session), chỉ là API key dán 1 lần rồi
// gắn vào mọi request qua header X-API-Key. Đọc lại mỗi request (không cache
// vào biến module) để LoginGate cập nhật key mà không cần reload trang.
export function csrfToken(): string {
  const cookie = document.cookie.split("; ").find((value) => value.startsWith("csrftoken="));
  return cookie ? decodeURIComponent(cookie.substring("csrftoken=".length)) : "";
}

async function hubFetch(path: string, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("X-CSRFToken", csrfToken());
  try {
    return await fetch(`/api/dataset-hub${path}`, { ...init, headers, credentials: "same-origin" });
  } catch (error) {
    if (!(error instanceof TypeError)) throw error;
    throw new TypeError(formatMessage("Không nhận được phản hồi từ Hub: {0} {1}. Kiểm tra kết nối mạng và trạng thái server. Với thao tác ghi, kiểm tra tiến trình trước khi gửi lại. Nguyên nhân: {2}", [String(init.method ?? "GET"), String(path), String(error.message)]));
  }
}

const API_KEY_STORAGE_KEY = "dataset-hub-api-key";
const GET_RETRY_DELAYS_MS = [250, 500, 1000, 2000] as const;
const RETRYABLE_HTTP_STATUSES = new Set([500, 502, 503, 504]);

async function responseErrorMessage(response: Response): Promise<string> {
  const detail = responseErrorDetail(await response.text(), response.statusText);
  return formatMessage("{0} Đường dẫn: {1}", [String(detail), String(new URL(response.url).pathname)]);
}

export function getStoredApiKey(): string | null {
  try {
    return localStorage.getItem(API_KEY_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredApiKey(key: string): void {
  localStorage.setItem(API_KEY_STORAGE_KEY, key);
  window.dispatchEvent(new Event("dataset-hub-credentials-changed"));
}

export function clearStoredApiKey(): void {
  localStorage.removeItem(API_KEY_STORAGE_KEY);
  window.dispatchEvent(new Event("dataset-hub-credentials-changed"));
}

function wait(milliseconds: number): Promise<void> {
  return new Promise((resolve) => { window.setTimeout(resolve, milliseconds); });
}

async function fetchGetWithRetry(path: string, init: RequestInit): Promise<Response> {
  let lastError: Error = new TypeError(`GET request was not attempted: path=${path}`);
  for (let attempt = 0; attempt <= GET_RETRY_DELAYS_MS.length; attempt += 1) {
    init.signal?.throwIfAborted();
    try {
      const response = await hubFetch(path, init);
      if (!RETRYABLE_HTTP_STATUSES.has(response.status) || attempt === GET_RETRY_DELAYS_MS.length) {
        return response;
      }
      lastError = new ApiError(response.status, await responseErrorMessage(response));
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

export type WorkforceJob = { id: number; task_id: number; task_name: string; assignee_id: number | null;
  assignee_name: string | null; images: number; stage: string; state: string; can_review: boolean;
  two_level_review: boolean };
export type WorkforcePage = { partner_managed: boolean; manager: boolean; can_annotate: boolean;
  current_user_id: number | null; candidates: {
    id: number; name: string }[]; total: number; unassigned: number; pending: number; approved: number; items:
  WorkforceJob[] };
export type WorkforceActivity = { user_id: number; name: string; working_ms: number; changes: number; last_seen:
   string | null; assigned: number; in_progress: number; pending: number; approved: number; rejected: number;
submitted_jobs: number; accepted_jobs: number; rejected_jobs: number; submissions: number; acceptances: number;
rejections: number; accepted_images: number };
export function getWorkforce(dataset: string, page: number, mine: boolean, person: number | null, status: string):
Promise<WorkforcePage> {
  return request(`/v1/datasets/${dataset}/workforce/jobs?${new URLSearchParams({
    page: String(page), mine: String(mine), person: String(person ?? 0), status,
  })}`);
}
export function getWorkforceActivity(dataset: string, days: number): Promise<{items: WorkforceActivity[]}> {
  return request(`/v1/datasets/${dataset}/workforce/activity?days=${days}`);
}
export interface PerformancePerson {
  user_id: number; name: string; working_ms: number; images: number; jobs: number; accepted: number; rejected: number;
  pending: number; returned: number; accuracy: number | null; ms_per_image: number | null; last_seen: string | null;
}
export interface WorkforcePerformance { days: number; people: PerformancePerson[]; total: PerformancePerson }
export interface PerformanceFrame {
  job_id: number; task_id: number; frame: number | null; image: string | null; content_sha256: string | null;
  working_ms: number; first_seen: string | null; last_seen: string | null; edited_at: string | null;
  result: "accepted" | "rejected" | "pending"; reason: string; reviewer: string | null; reviewed_at: string | null; returned: number;
}
export function getWorkforcePerformance(
  dataset: string, days: number, signal: AbortSignal,
): Promise<WorkforcePerformance> {
  return request(`/v1/datasets/${dataset}/workforce/performance?days=${days}`, { signal });
}
export function getWorkforcePerformanceFrames(dataset: string, person: number, days: number, signal: AbortSignal):
Promise<PerformanceFrame[]> {
  return request(`/v1/datasets/${dataset}/workforce/performance/${person}/frames?days=${days}`, { signal });
}
export function getAnnotatorPerformance(days: number): Promise<{items: WorkforceActivity[]}> {
  return request(`/v1/admin/annotators/performance?days=${days}`);
}

export type WorkforceTeamDraft = { revision: number; manager_id: string; reviewer_ids: string[]; annotator_ids:
string[] };
export type WorkforceQuotaDraft = { revision: number; max_active_jobs: number; max_rejections_per_unit: number };
export type AnnotatorCapacity = {
  user_id: string; cvat_id: number; name: string; annotator_only: boolean;
  revision: number; max_active_images: number | null;
  active_jobs: number; active_images: number; unopened_images: number; review_images: number;
  edited_images: number; confirmed_images: number; untouched_images: number; unknown_images: number;
};
export type WorkforceCapacity = {
  quota: WorkforceQuotaDraft | null; capacity_revision: number;
  active_max_jobs: number | null; active_rejection_limit: number | null; items: AnnotatorCapacity[];
};
export function getWorkforceCapacity(): Promise<WorkforceCapacity> {
  return request("/v1/admin/workforce/capacity");
}
export function saveGlobalWorkforceQuota(body: WorkforceQuotaDraft): Promise<WorkforceQuotaDraft> {
  return request("/v1/admin/workforce/quota", { method: "PUT", body: JSON.stringify(body) });
}
export function activateGlobalWorkforceCapacity(quotaRevision: number, capacityRevision: number):
Promise<WorkforceCapacity> {
  return request("/v1/admin/workforce/capacity", {
    method: "POST",
    body: JSON.stringify({
      quota_revision:
     quotaRevision,
      capacity_revision: capacityRevision,
    }),
  });
}
export function saveAnnotatorCapacity(person: string, revision: number, maxActiveImages: number | null): Promise<{
  revision: number; max_active_images: number | null }> {
  return request(`/v1/admin/workforce/annotators/${person}/capacity`, {
    method: "PUT",
    body: JSON.stringify({ revision, max_active_images: maxActiveImages }),
  });
}
export type WorkforcePlanning = {
  team: WorkforceTeamDraft | null; quota: WorkforceQuotaDraft | null;
  people: { id: string; name: string; cvat_id: number; annotator_only: boolean; is_admin: boolean }[];
  can_edit_quota: boolean; activation: "draft";
  active_max_jobs: number | null; capacity_revision: number;
  active_rejection_limit: number | null;
  auto_allocation: boolean; allocation_error: string | null; allocated_team_revision: number | null;
};
export type WorkforcePreview = {
  team_revision: number; quota_revision: number; waiting: number; activation: "draft";
  items: { job_id: number; images: number; assignee_id: string | null; reason: "balanced" | "quota_full" }[];
};
export function getWorkforcePlanning(dataset: string): Promise<WorkforcePlanning> {
  return request(`/v1/datasets/${dataset}/workforce/planning`);
}
export function saveWorkforceTeam(dataset: string, body: WorkforceTeamDraft): Promise<WorkforceTeamDraft> {
  return request(`/v1/datasets/${dataset}/workforce/planning/team`, { method: "PUT", body: JSON.stringify(body) });
}
export function previewWorkforceAllocation(dataset: string): Promise<WorkforcePreview> {
  return request(`/v1/datasets/${dataset}/workforce/planning/preview`);
}
export function applyWorkforceAllocation(dataset: string, teamRevision: number, quotaRevision: number): Promise<{
  assigned: number; waiting: number }> {
  return request(`/v1/datasets/${dataset}/workforce/planning/assign`, {
    method: "POST",
    body: JSON.stringify({ team_revision: teamRevision, quota_revision: quotaRevision }),
  });
}
export type AnnotatorAssignedJob = { id: number; task_id: number; task_name: string; dataset_id: string;
  dataset_name: string; images: number; stage: string; state: string; partner: boolean };
export function getAnnotatorAssignedJobs(person: number, page: number): Promise<{total: number; items:
AnnotatorAssignedJob[]}> {
  return request(`/v1/admin/annotators/${person}/jobs?page=${page}`);
}
export type WorkforceEvent = {timestamp: string; scope: string; task_id: number | null; job_id: number | null;
  count: number | null};
export function getWorkforceEvents(dataset: string, person: number, days: number, page: number): Promise<{items:
WorkforceEvent[]; more: boolean}> {
  return request(`/v1/datasets/${dataset}/workforce/activity/${person}/events?days=${days}&page=${page}`);
}
export function assignWorkforceJob(dataset: string, job: number, assignee: number | null): Promise<{ok: boolean}> {
  return request(`/v1/datasets/${dataset}/workforce/jobs/${job}/assignee`, {
    method: "PUT",
    body: JSON.stringify({ assignee_id: assignee }),
  });
}
export type UntouchedTransferPreview = {
  revision: number; total_images: number; movable_images: number; movable_units: number;
  protected_images: number; reason: string | null;
};
export function previewUntouchedTransfer(dataset: string, job: number): Promise<UntouchedTransferPreview> {
  return request(`/v1/datasets/${dataset}/workforce/jobs/${job}/transfer`);
}
export function transferUntouchedImages(dataset: string, job: number, revision: number, assignee: number): Promise<{
  job_id: number; images: number; remaining_images: number}> {
  return request(`/v1/datasets/${dataset}/workforce/jobs/${job}/transfer`, {
    method: "POST", body: JSON.stringify({ revision, assignee_id: assignee }),
  });
}
export function submitWorkforceJob(dataset: string, job: number): Promise<{ok: boolean}> {
  return request(`/v1/datasets/${dataset}/workforce/jobs/${job}/submit`, { method: "POST" });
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
  const response = method === "GET" ?
    await fetchGetWithRetry(path, requestInit) :
    await hubFetch(path, requestInit);
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
  }
  return (await response.json()) as T;
}

export async function fetchImageThumbnail(
  contentSha256: string,
  signal: AbortSignal,
): Promise<Blob> {
  const apiKey = getStoredApiKey();
  const response = await hubFetch(
    `/v1/images/${encodeURIComponent(contentSha256)}/thumbnail`,
    {
      headers: apiKey ? { "X-API-Key": apiKey } : {},
      signal,
    },
  );
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
  }
  const contentType = response.headers.get("Content-Type") ?? "";
  if (!contentType.startsWith("image/")) {
    throw new TypeError(
      formatMessage("Thumbnail response for image {0} has invalid Content-Type: {1}", [String(contentSha256), String(contentType || "missing")]),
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

export async function getLabelTemplate(task: string): Promise<Blob> {
  const apiKey = getStoredApiKey();
  const response = await fetchGetWithRetry(`/v1/tasks/${encodeURIComponent(task)}/template`, {
    headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) throw new ApiError(response.status, await responseErrorMessage(response));
  return response.blob();
}

// ── Danh tính người dùng hiện tại ────────────────────────────────────────────
export function getCurrentUser(signal: AbortSignal): Promise<CurrentUserResponse> {
  return request<CurrentUserResponse>("/v1/me", { signal });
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

export function listUsers(signal: AbortSignal): Promise<AdminUserResponse[]> {
  return request<AdminUserResponse[]>("/v1/admin/users", { signal });
}

export function rotateUserApiKey(userId: string): Promise<UserCreateResponse> {
  return request<UserCreateResponse>(`/v1/admin/users/${encodeURIComponent(userId)}/api-key`, { method: "POST" });
}

export async function setupPasswordLogin(userId: string, body: { username: string; password: string; email: string },
): Promise<void> {
  const response = await hubFetch(`/v1/admin/users/${encodeURIComponent(userId)}/password-login`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!response.ok) throw new ApiError(response.status, await responseErrorMessage(response));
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
  const response = await hubFetch(`/v1/admin/users/${encodeURIComponent(userId)}`, {
    method: "DELETE",
    headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
  }
}

// ── Chia sẻ dataset theo user (viewer/editor) ────────────────────────────────
// Chỉ owner của dataset hoặc admin mới gọi PUT/DELETE thành công — editor bị
// 403 dù editor đi qua mọi route sửa dataset khác (xem
// storage_api/routers/datasets.py::_require_owner_or_admin).
export function listDatasetMembers(datasetId: string, signal: AbortSignal): Promise<DatasetMemberResponse[]> {
  return request<DatasetMemberResponse[]>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/members`,
    { signal },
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
  const response = await hubFetch(
    `/v1/datasets/${encodeURIComponent(datasetId)}/members/${encodeURIComponent(userId)}`,
    { method: "DELETE", headers: apiKey ? { "X-API-Key": apiKey } : {} },
  );
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
  }
}

// SEC-09/AUD-02, phạm vi tối thiểu — chỉ owner/admin xem được, cùng quyền với
// quản lý member (log này lộ ai có quyền gì trên dataset).
export function getDatasetAuditLog(
  datasetId: string,
  limit: number,
  offset: number,
  signal: AbortSignal,
): Promise<AuditLogResponse> {
  return request<AuditLogResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/audit-log?limit=${limit}&offset=${offset}`,
    { signal },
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

// ── Registry bộ dữ liệu ──────────────────────────────────────────────────────
export function searchDatasets(body: DatasetSearchRequest, signal: AbortSignal | undefined):
Promise<DatasetSearchResponse> {
  return request<DatasetSearchResponse>("/v1/datasets/search", {
    signal,
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function createDatasetExport(
  datasetId: string, version: string | null, cvatJobIds: number[] | null = null,
): Promise<DatasetExportStatus> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/exports`, {
    method: "POST",
    body: JSON.stringify({ dataset_version: version, ...(cvatJobIds ? { cvat_job_ids: cvatJobIds } : {}) }),
  });
}

export function getDatasetExport(datasetId: string, exportId: string): Promise<DatasetExportStatus> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/exports/${encodeURIComponent(exportId)}`);
}

export function cancelDatasetExport(datasetId: string, exportId: string): Promise<void> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/exports/${encodeURIComponent(exportId)}`, {
    method:
     "DELETE",
  });
}

export function createDataset(body: DatasetCreateRequest): Promise<DatasetResponse> {
  return request<DatasetResponse>("/v1/datasets", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getDatasetOwners(): Promise<Array<{ user_id: string; display_name: string }>> {
  return request("/v1/datasets/owners");
}

export function getDataset(datasetId: string, signal: AbortSignal): Promise<DatasetResponse> {
  return request<DatasetResponse>(`/v1/datasets/${encodeURIComponent(datasetId)}`, { signal });
}

export function getDatasetLinks(datasetId: string, signal: AbortSignal): Promise<DatasetLinks> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/links`, { signal });
}

export function addDatasetLink(datasetId: string, sourceId: string): Promise<DatasetLinks> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/links`, {
    method: "POST", body: JSON.stringify({ source_dataset_id: sourceId }),
  });
}

export function removeDatasetLink(datasetId: string, sourceId: string): Promise<DatasetLinks> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/links/${encodeURIComponent(sourceId)}`, {
    method:
     "DELETE",
  });
}

// Xoá registry của dataset
// (annotation_sets, image_aliases, ingest_*, versions). KHÔNG xoá blobs/images
// nếu dataset khác vẫn dùng chung nội dung content-addressed đó.
// Không dùng request<T>() vì response là 204 No Content (không có JSON để parse),
// nhưng vẫn phải tự gắn X-API-Key — thiếu nó luôn 401 dù key đã đăng nhập đúng
// (bug thật đã xảy ra: request<T>() là nơi DUY NHẤT tự gắn header này).
export async function deleteDataset(datasetId: string): Promise<void> {
  const apiKey = getStoredApiKey();
  const response = await hubFetch(`/v1/datasets/${encodeURIComponent(datasetId)}`, {
    method: "DELETE",
    headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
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

// Hoàn tất một dataset đã ở Trash: xoá registry và blob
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
  const response = await hubFetch("/v1/uploads/direct", {
    method: "POST",
    body: form,
    headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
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

export function listSources(datasetId: string, signal: AbortSignal): Promise<IngestSourceResponse[]> {
  return request<IngestSourceResponse[]>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/sources`, { signal },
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
  const response = await hubFetch(
    `/v1/datasets/${encodeURIComponent(datasetId)}/sources/${encodeURIComponent(sourceId)}`,
    { method: "DELETE", headers: apiKey ? { "X-API-Key": apiKey } : {} },
  );
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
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

// Endpoint prelabel previews, runs and immutable versions.
export type PrelabelPreview = { preview_id: string; content_sha256: string; result: InferResult };
export function getPrelabelDefaults(datasetId: string, signal: AbortSignal): Promise<{
  prompt: string; max_tokens: number;
}> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/prelabel/defaults`, { signal });
}
export async function previewPrelabel(
  datasetId: string, config: PrelabelEndpointConfig, hash: string, signal: AbortSignal,
): Promise<PrelabelPreview> {
  const started = performance.now();
  type Progress = Omit<PrelabelPreview, "result"> & {
    status: "pending" | "running" | "done" | "failed"; result: InferResult | null; error_msg: string | null;
  };
  const path = `/v1/datasets/${encodeURIComponent(datasetId)}/prelabel/preview`;
  let preview = await request<Progress>(path, {
    method: "POST", body: JSON.stringify({ ...config, content_sha256: hash }), signal,
  });
  while (preview.status === "pending" || preview.status === "running") {
    await new Promise<void>((resolve) => { window.setTimeout(resolve, 1000); });
    signal.throwIfAborted();
    preview = await request<Progress>(`${path}/${encodeURIComponent(preview.preview_id)}`, { signal });
  }
  if (preview.status === "failed" || preview.result === null) {
    throw new ApiError(422, preview.error_msg ?? formatMessage("Preview {0} finished without a result", [String(preview.preview_id)]));
  }
  return {
    preview_id: preview.preview_id,
    content_sha256: preview.content_sha256,
    result: { ...preview.result, request_elapsed_ms: Math.round(performance.now() - started) },
  };
}
export function startEndpointPrelabel(datasetId: string, previewId: string): Promise<PrelabelRunResponse> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/prelabel/endpoint/run`, {
    method: "POST", body: JSON.stringify({ preview_id: previewId }),
  });
}

export function listPrelabelRuns(datasetId: string, signal: AbortSignal): Promise<PrelabelRunResponse[]> {
  return request<PrelabelRunResponse[]>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/prelabel/runs`,
    { signal },
  );
}

export function getPrelabelRun(runId: string): Promise<PrelabelRunResponse> {
  return request<PrelabelRunResponse>(`/v1/prelabel/runs/${encodeURIComponent(runId)}`);
}

export async function getPrelabelFailures(
  runId: string, limit: number, offset: number, signal: AbortSignal,
): Promise<PrelabelFailuresResponse> {
  const result = await request<PrelabelFailuresResponse>(
    `/v1/prelabel/runs/${encodeURIComponent(runId)}/failures?limit=${limit}&offset=${offset}`, { signal },
  );
  if (!result || !Number.isSafeInteger(result.total) || result.total < 0 || !Array.isArray(result.items) ||
      !result.items.every((item) => item && typeof item.content_sha256 === "string" &&
        /^[0-9a-f]{64}$/.test(item.content_sha256) && typeof item.original_name === "string" &&
        Number.isSafeInteger(item.retry_count) && item.retry_count >= 0 &&
        (item.error_msg === null || typeof item.error_msg === "string") &&
        (item.failed_at === null || (typeof item.failed_at === "string" && Number.isFinite(Date.parse(item.failed_at)))))) {
    throw new Error(formatMessage("Invalid Prelabel failures response: run_id={0}, limit={1}, offset={2}; expected total and image diagnostics", [String(runId), String(limit), String(offset)]));
  }
  return result;
}

export function retryEndpointPrelabel(runId: string, previewId: string): Promise<PrelabelRunResponse> {
  return request(`/v1/prelabel/runs/${encodeURIComponent(runId)}/retry`, {
    method: "POST", body: JSON.stringify({ preview_id: previewId }),
  });
}

export async function getPrelabelResults(
  runId: string, limit: number, offset: number, signal: AbortSignal,
): Promise<PrelabelResultsResponse> {
  const result = await request<PrelabelResultsResponse>(
    `/v1/prelabel/runs/${encodeURIComponent(runId)}/results?limit=${limit}&offset=${offset}`, { signal },
  );
  if (!result || !Number.isSafeInteger(result.total) || result.total < 0 || !Array.isArray(result.items) ||
      !result.items.every((item) => item && /^[0-9a-f]{64}$/.test(item.content_sha256) &&
        typeof item.original_name === "string" &&
        (item.width === null || (Number.isSafeInteger(item.width) && item.width > 0)) &&
        (item.height === null || (Number.isSafeInteger(item.height) && item.height > 0)) &&
        (item.completed_at === null || (typeof item.completed_at === "string" && Number.isFinite(Date.parse(item.completed_at)))))) {
    throw new Error(formatMessage("Invalid Prelabel results response: run_id={0}, limit={1}, offset={2}", [String(runId), String(limit), String(offset)]));
  }
  return result;
}

export function getPrelabelResult(runId: string, hash: string, signal: AbortSignal): Promise<InferResult> {
  return request(`/v1/prelabel/runs/${encodeURIComponent(runId)}/results/${encodeURIComponent(hash)}`, { signal });
}

export function cancelPrelabelRun(runId: string): Promise<PrelabelRunResponse> {
  return request<PrelabelRunResponse>(
    `/v1/prelabel/runs/${encodeURIComponent(runId)}/cancel`,
    { method: "POST" },
  );
}

export function pausePrelabelRun(runId: string): Promise<PrelabelRunResponse> {
  return request<PrelabelRunResponse>(
    `/v1/prelabel/runs/${encodeURIComponent(runId)}/pause`,
    { method: "POST" },
  );
}

export function resumePrelabelRun(runId: string): Promise<PrelabelRunResponse> {
  return request<PrelabelRunResponse>(
    `/v1/prelabel/runs/${encodeURIComponent(runId)}/resume`,
    { method: "POST" },
  );
}

export function releasePrelabelRun(
  runId: string,
  datasetVersion: string,
  createdBy: string,
): Promise<VersionResponse> {
  return request<VersionResponse>(
    `/v1/prelabel/runs/${encodeURIComponent(runId)}/release`,
    {
      method: "POST",
      body: JSON.stringify({ dataset_version: datasetVersion, created_by: createdBy }),
    },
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
export function searchAssets(body: SearchRequest, signal: AbortSignal): Promise<SearchResponse> {
  return request<SearchResponse>("/v1/assets/search", {
    signal,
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
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(
      datasetVersion)}/annotation-rows/search`,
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
  signal: AbortSignal,
): Promise<VersionStatsResponse> {
  return request<VersionStatsResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(datasetVersion)}/stats`,
    { signal },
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
// `created_by` ở đây (và ở restoreVersion/commitAnnotation/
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

export function reviewDatasetVersion(
  datasetId: string, version: string,
  body: { status: "approved" | "rejected"; expected_status: VersionResponse["release_status"]; note: string },
): Promise<VersionResponse> {
  return request<VersionResponse>(`/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(
    version)}/review`, {
    method: "POST", body: JSON.stringify(body),
  });
}

export function getDatasetVersionRelease(datasetId: string, version: string): Promise<{ version: VersionResponse;
  manifest: VersionManifest }> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(version)}/release`);
}

export function getWorkingState(datasetId: string): Promise<WorkingState> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/working-state`);
}

export function revertVersion(datasetId: string, version: string, body: { expected_generation: number;
  confirm_version: string }): Promise<WorkingState> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(version)}/revert`, {
    method: "POST", body: JSON.stringify(body),
  });
}

export function compareVersionImages(datasetId: string, before: string | null, after: string | null, offset:
number): Promise<VersionImageChanges> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/versions/diff`, {
    method: "POST",
    body: JSON.stringify({
      before, after, offset, limit: 30,
    }),
  });
}

// Đọc lại ĐÚNG partition Iceberg đã ghi lúc freeze — không phải trạng thái
// sống hiện tại. Dùng khi versionContext trỏ vào 1 version cụ thể (không
// phải "live").
export function getVersionMembers(
  datasetId: string,
  datasetVersion: string,
  params: { cursor?: number | null; limit?: number; split?: "train" | "val" | "test" },
  signal: AbortSignal,
): Promise<VersionMembersResponse> {
  const query = new URLSearchParams();
  if (params.cursor != null) query.set("cursor", String(params.cursor));
  if (params.limit != null) query.set("limit", String(params.limit));
  if (params.split != null) query.set("split", params.split);
  const qs = query.toString();
  return request<VersionMembersResponse>(
    `/v1/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(datasetVersion)}/members${
      qs ? `?${qs}` : ""}`,
    { signal },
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
    `/v1/datasets/${encodeURIComponent(datasetId)}/activity${qs ? `?${qs}` : ""}`,
  );
}

export { ApiError };

export function listCVATTasks(datasetId: string, signal: AbortSignal): Promise<import("./types").CVATTask[]> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/cvat/tasks`, { signal });
}

export function deleteCVATAssignment(datasetId: string): Promise<{ deleted_tasks: number; deleted_project: boolean }> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/cvat/assignment`, { method: "DELETE" });
}

export function getCVATSyncStatus(taskId: number, signal: AbortSignal): Promise<import("./types").CVATSyncStatus |
   null> {
  return request(`/v1/cvat/tasks/${taskId}/sync`, { signal });
}

export type FrameProgress = {
  status: "untouched" | "edited" | "confirmed" | "unknown";
  fingerprint: string; generation: number; can_confirm: boolean;
};

export function getFrameProgress(job: number, frame: number, signal: AbortSignal): Promise<FrameProgress | null> {
  return request(`/v1/cvat/jobs/${job}/frames/${frame}/progress`, { signal });
}

export function getFrameDocumentLabels(job: number, frame: number, signal: AbortSignal):
Promise<import("./types").ImageLabels[]> {
  return request(`/v1/cvat/jobs/${job}/frames/${frame}/document-labels`, { signal });
}

export function confirmFrameProgress(job: number, frame: number, progress: FrameProgress): Promise<FrameProgress> {
  return request(`/v1/cvat/jobs/${job}/frames/${frame}/progress`, {
    method: "POST", body: JSON.stringify({ fingerprint: progress.fingerprint, generation: progress.generation }),
  });
}

export function getCVATHistoryImage(taskId: number, name: string, signal: AbortSignal):
Promise<import("./types").AliasItem | null> {
  return request(`/v1/cvat/tasks/${taskId}/history-image?name=${encodeURIComponent(name)}`, { signal });
}

export type HistoryShape = {
  type: string; frame: number; label_id: number; points: number[]; rotation: number;
  group: number; occluded: boolean; outside: boolean; z_order: number;
  attributes: { spec_id: number; value: string }[];
};

export function getCVATHistoryShapes(taskId: number, name: string, revision: string, signal: AbortSignal): Promise<{
  frame: number; shapes: HistoryShape[]; tags: { frame: number; label_id: number; group: number; attributes: {
    spec_id: number; value: string }[] }[] }> {
  return request(`/v1/cvat/tasks/${taskId}/history-shapes?name=${encodeURIComponent(
    name)}&revision=${encodeURIComponent(revision)}`, { signal });
}

export interface CVATHandoffShapes {
  frame: number;
  handed_off_at: string;
  shapes: HistoryShape[];
  tags: { frame: number; label_id: number; group: number; attributes: { spec_id: number; value: string }[] }[];
}

/** The labels a job frame was handed to the annotator with (the CVAT import), for comparing the submitted work. */
export function getCVATHandoffShapes(jobId: number, name: string, signal: AbortSignal): Promise<CVATHandoffShapes> {
  return request(`/v1/cvat/jobs/${jobId}/handoff-shapes?name=${encodeURIComponent(name)}`, { signal });
}

export function getCVATReviewSummary(datasetId: string): Promise<import("./types").CVATReviewSummary> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/cvat/review-summary`);
}

export function provisionCVAT(datasetId: string, body: { task: string; labels: string[]; capacity: number }):
Promise<import("./types").CVATTask[]> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/cvat/provision`, {
    method: "POST",
    body:
     JSON.stringify(body),
  });
}

export interface CVATProvisionStatus {
  state: "queued" | "completed" | "failed";
  error: string | null;
}

export function getCVATProvisionStatus(datasetId: string, signal: AbortSignal): Promise<CVATProvisionStatus | null> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/cvat/provision-all`, { signal });
}

export function provisionAllCVAT(datasetId: string, body: { task: string; labels: string[] }):
Promise<CVATProvisionStatus> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/cvat/provision-all`, {
    method: "POST",
    body:
     JSON.stringify(body),
  });
}

export interface PendingVersionReview {
  dataset_id: string;
  dataset_name: string;
  dataset_version: string;
  created_by: string;
  created_at: string;
  member_count: number;
}

export const workNotificationTitles = {
  assigned: translate("Job mới được giao"),
  submitted: translate("Job chờ review"),
  returned: translate("Job bị trả sửa"),
  reviewed: translate("Job chờ admin nghiệm thu"),
  accepted: translate("Job đã nghiệm thu"),
  frame_rejected: "Ảnh cần sửa",
  issue_opened: translate("Issue mới"),
  help_requested: translate("Cần hỗ trợ"),
  issue_commented: translate("Trao đổi mới"),
  issue_resolved: translate("Issue đã xử lý"),
  issue_reopened: translate("Issue được mở lại"),
  view_paused: translate("Tạm dừng xem ảnh"),
  job_flagged: translate("Job bất thường"),
  question_asked: translate("Câu hỏi mới"),
  question_answered: translate("Câu hỏi đã được trả lời"),
};

export interface WorkNotification {
  id: number;
  kind: keyof typeof workNotificationTitles;
  task_id: number;
  task_name: string;
  dataset_name: string;
  job_id: number;
  frame: number | null;
  issue_id: number | null;
  issue_resolved: boolean | null;
  partner: boolean;
  stage: "annotation" | "validation" | "acceptance";
  state: "new" | "in progress" | "completed" | "rejected";
  actor: string | null;
  message: string;
  created_at: string;
  read_at: string | null;
}

export interface WorkInbox {
  items: WorkNotification[];
  total: number;
  unread: number;
  latest_id: number | null;
}

export async function getWorkNotifications(offset: number, unread: boolean): Promise<WorkInbox> {
  const response = await request<WorkInbox>(`/v1/work-notifications?offset=${offset}&unread=${unread}`);
  if (!Number.isInteger(response.total) || response.total < 0 || !Number.isInteger(response.unread) ||
    response.unread < 0 || !(response.latest_id === null ||
      (Number.isInteger(response.latest_id) && response.latest_id > 0)) ||
    !Array.isArray(response.items) || response.items.some((item) => !item || !Number.isInteger(item.id) ||
    item.id < 1 || !Object.hasOwn(workNotificationTitles, item.kind) ||
    !Number.isInteger(item.job_id) || item.job_id < 1 ||
    !Number.isInteger(item.task_id) || item.task_id < 1 || typeof item.task_name !== "string" ||
    typeof item.dataset_name !== "string" ||
    !(item.frame === null || (Number.isInteger(item.frame) && item.frame >= 0)) ||
    !(item.issue_id === null || (Number.isInteger(item.issue_id) && item.issue_id > 0)) ||
    !(item.issue_resolved === null || typeof item.issue_resolved === "boolean") ||
    !["annotation", "validation", "acceptance"].includes(item.stage) ||
    !["new", "in progress", "completed", "rejected"].includes(item.state) ||
    !(item.actor === null || typeof item.actor === "string") || typeof item.message !== "string" ||
    typeof item.created_at !== "string" || !Number.isFinite(Date.parse(item.created_at)) ||
    !(item.read_at === null || (typeof item.read_at === "string" && Number.isFinite(Date.parse(item.read_at)))))) {
    throw new Error(translate("Thông báo công việc: dữ liệu API không hợp lệ."));
  }
  return response;
}

export function readWorkNotification(id: number): Promise<{ read: boolean }> {
  return request(`/v1/work-notifications/${id}/read`, { method: "PUT" });
}

export function readWorkInbox(throughId: number): Promise<{ read: boolean }> {
  return request("/v1/work-notifications/read", { method: "PUT", body: JSON.stringify({ through_id: throughId }) });
}

export async function getPendingVersionReviews(offset: number): Promise<{ total: number; items:
PendingVersionReview[] }> {
  const response = await request<{ total: number; items: PendingVersionReview[] }
  >(`/v1/admin/version-reviews?offset=${offset}&limit=20`);
  if (!Number.isInteger(response.total) || response.total < 0 || !Array.isArray(response.items) ||
     response.items.some((item) => !item || typeof item.dataset_id !== "string" ||
     typeof item.dataset_name !== "string" ||
    typeof item.dataset_version !== "string" || typeof item.created_by !== "string" ||
    typeof item.created_at !== "string" || !Number.isFinite(Date.parse(item.created_at)) ||
    !Number.isInteger(item.member_count) || item.member_count < 0)) {
    throw new Error(translate("Thông báo duyệt phiên bản: dữ liệu API không hợp lệ."));
  }
  return response;
}

export function getWorkspaceSummary(datasetId: string, hashes: string[], version: string | null, signal:
AbortSignal): Promise<import("./types").ImageSummary[]> {
  return request(`/v1/datasets/${datasetId}/workspace/summary`, {
    method: "POST",
    body: JSON.stringify({
      hashes,
      version,
    }),
    signal,
  });
}

export function getImageWorkspace(datasetId: string, hash: string, version: string | null, revision: string | null,
  historyCursor: string | null, signal: AbortSignal): Promise<import("./types").ImageWorkspace> {
  return request(`/v1/datasets/${datasetId}/workspace/images/${hash}`, {
    method: "POST", body: JSON.stringify({ version, revision, history_cursor: historyCursor }), signal,
  });
}

export function applyWorkspaceUpdate(datasetId: string, body: {
  update_id: string; expected_generation: number; remove_hashes: string[]; annotation_set_ids: string[];
  kie_schemas?: import("./types").JsonValue;
}): Promise<WorkingState> {
  return request<WorkingState>(`/v1/datasets/${encodeURIComponent(datasetId)}/workspace/updates`, {
    method: "POST", body: JSON.stringify(body),
  });
}

export function getDatasetKieSchemas(datasetId: string, signal: AbortSignal): Promise<import("./types").JsonValue> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/workspace/kie-schemas`, { signal });
}

export function resumeWorkspaceUpdate(datasetId: string, updateId: string): Promise<WorkingState> {
  return request<WorkingState>(`/v1/datasets/${encodeURIComponent(
    datasetId)}/workspace/updates/${encodeURIComponent(updateId)}/resume`, { method: "POST" });
}

export function startVersionComparison(datasetId: string, before: string | null, after: string | null, signal:
AbortSignal): Promise<ComparisonTicket> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/versions/comparisons`, {
    method: "POST", body: JSON.stringify({ before, after }), signal,
  });
}
export function getVersionComparison(datasetId: string, ticket: ComparisonTicket, offset: number, signal:
AbortSignal): Promise<ComparisonProgress> {
  const query = new URLSearchParams({ ...ticket, offset: String(offset), limit: "30" });
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/versions/comparisons?${query}`, { signal });
}

export function retryVersionComparison(datasetId: string, ticket: ComparisonTicket): Promise<ComparisonTicket> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/versions/comparisons/retry`, {
    method: "POST", body: JSON.stringify(ticket),
  });
}

export function archiveReviewRequest<T>(datasetId: string, suffix: string, init: RequestInit): Promise<T> {
  return request<T>(`/v1/datasets/${datasetId}/archive-reviews${suffix}`, init);
}

export function listUploadSessions(datasetId: string, signal: AbortSignal): Promise<UploadSessionResponse[]> {
  return request(`/v1/datasets/${encodeURIComponent(datasetId)}/upload-sessions`, { signal });
}

export interface DocumentItem { document_id: string; sample_path: string; page_count: number }
export function listDocuments(datasetId: string, query: string, cursor: string, signal: AbortSignal): Promise<{
  items: DocumentItem[]; next_cursor: string | null }> {
  return request(`/v1/datasets/${datasetId}/documents?query=${encodeURIComponent(
    query)}&cursor=${encodeURIComponent(cursor)}`, { signal });
}
export function getDocumentPages(datasetId: string, documentId: string, offset: number, signal: AbortSignal):
Promise<{ items: AliasItem[]; next_offset: number | null }> {
  return request(`/v1/datasets/${datasetId}/document-pages?document_id=${encodeURIComponent(
    documentId)}&offset=${offset}`, { signal });
}

export function reviewWorkforceJob(dataset: string, job: number, action: "review" | "accept" | "reject"): Promise<{
  ok: boolean}> {
  return request(`/v1/datasets/${dataset}/workforce/jobs/${job}/review`, {
    method: "POST",
    body: JSON.stringify({ action, frames: null }),
  });
}

export function enableDocumentLabels(taskId: number): Promise<{ enabled: boolean }> {
  return request(`/v1/cvat/tasks/${taskId}/document-labels`, { method: "POST" });
}

interface CVATObjectPreparation { migrated: number; task_categories: string[] }

export interface CVATProjectLabelSettings { dataset_id: string; task_categories: string[]; can_edit: boolean }

export async function getCVATProjectLabelSettings(projectId: number, signal: AbortSignal):
Promise<CVATProjectLabelSettings | null> {
  const result = await request<Partial<CVATProjectLabelSettings> |
     null>(`/v1/cvat/projects/${projectId}/label-settings`, { signal });
  if (result === null) return null;
  if (!result || typeof result.dataset_id !== "string" || typeof result.can_edit !== "boolean" ||
    !Array.isArray(result.task_categories) || !result.task_categories.every((task) => typeof task === "string")) {
    throw new Error(
      formatMessage("Invalid project label settings: project_id={0}; expected dataset_id, task_categories and can_edit", [String(projectId)]));
  }
  return { dataset_id: result.dataset_id, task_categories: result.task_categories, can_edit: result.can_edit };
}

export async function prepareCVATObjects(jobId: number): Promise<CVATObjectPreparation> {
  const result = await request<Partial<CVATObjectPreparation>>(`/v1/cvat/jobs/${jobId}/objects`, { method: "POST" });
  if (!result || typeof result.migrated !== "number" || !Number.isInteger(result.migrated) || result.migrated < 0 ||
    !Array.isArray(result.task_categories) || !result.task_categories.every((task) => typeof task === "string")) {
    throw new Error(formatMessage("Invalid CVAT object preparation response: job_id={0}; expected migrated and task_categories", [String(jobId)]));
  }
  return { migrated: result.migrated, task_categories: result.task_categories };
}

export function previewDatasetMerge(sourceIds: string[]): Promise<DatasetMergePreview> {
  return request("/v1/datasets/merge/preview", { method: "POST", body: JSON.stringify({ source_ids: sourceIds }) });
}

export function mergeDatasets(body: DatasetMergeRequest): Promise<DatasetResponse> {
  return request("/v1/datasets/merge", { method: "POST", body: JSON.stringify(body) });
}

export type FrameReview = {
  revision: string; status: "pending" | "accepted" | "rejected"; reason: string;
  history: { id: number; actor: string; decision: string; reason: string; at: string }[];
  can_review: boolean; can_approve_all: boolean; can_accept: boolean; partner: boolean; accepted: number;
  rejected: number[]; pending: number[]; total: number; actor_id: number | null; reviewed_at: string | null;
  open_issues: { id: number; frame: number }[];
  job_stage: "annotation" | "validation" | "acceptance";
  job_state: "new" | "in progress" | "rejected" | "completed";
};

export async function getFrameReview(job: number, frame: number, signal: AbortSignal): Promise<FrameReview | null> {
  const review = await request<FrameReview | null>(`/v1/cvat/jobs/${job}/frames/${frame}/review`, { signal });
  if (review !== null && (!Array.isArray(review.open_issues) || review.open_issues.some((issue) => (
    !issue || !Number.isInteger(issue.id) || !Number.isInteger(issue.frame))) ||
    !["annotation", "validation", "acceptance"].includes(review.job_stage) ||
    !["new", "in progress", "rejected", "completed"].includes(review.job_state))) {
    throw new Error(formatMessage("Phản hồi duyệt ảnh không có danh sách issue hợp lệ: job={0}, frame={1}. Cập nhật backend và UI cùng phiên bản.", [String(job), String(frame)]));
  }
  return review;
}

export type ImageOrientationOperation = "rotate_clockwise" | "rotate_counterclockwise" | "flip_horizontal" | "flip_vertical";

/** Turns the stored image as shown in every job and export; labels and issues on it move with it. */
export function correctImageOrientation(job: number, frame: number, operation: ImageOrientationOperation):
Promise<{ orientation: number; width: number; height: number }> {
  return request(`/v1/cvat/jobs/${job}/frames/${frame}/orientation`, {
    method: "POST", body: JSON.stringify({ operation }),
  });
}

export type FrameReviewAction = "accepted" | "rejected" | "approve_all" | "reject_all";

/** `reason` is read only by reject_all: one note that returns every image of the job. */
export function saveFrameReview(job: number, frame: number, revision: string,
  action: FrameReviewAction, reason = ""): Promise<FrameReview> {
  return request(`/v1/cvat/jobs/${job}/frames/${frame}/review`, {
    method: "POST", body: JSON.stringify({ revision, action, reason }),
  });
}

export type PartnerMember = { id: number; name: string; reviewer: boolean; administrator: boolean };
export type ProvisionLabelOptions = {
  task_categories: string[]; configured_labels: string[]; kie_fields: string[]; has_annotation_sources: boolean;
  builtin_labels: Record<string, string[]>;
};

function validateProvisionLabels(value: ProvisionLabelOptions): ProvisionLabelOptions {
  const strings = (items: string[]): boolean => Array.isArray(items) && items.every((item) => typeof item === "string");
  if (!value || !strings(value.task_categories) || !strings(value.configured_labels) || !strings(value.kie_fields) ||
    typeof value.has_annotation_sources !== "boolean" || !value.builtin_labels ||
    typeof value.builtin_labels !== "object" || Array.isArray(value.builtin_labels) || !Object.values(value.builtin_labels).every(strings)) {
    throw new Error(translate("Invalid CVAT label options: expected task categories, class names, KIE fields, source status and built-in classes"));
  }
  return value;
}

export async function getProvisionLabelOptions(dataset: string, signal: AbortSignal): Promise<ProvisionLabelOptions> {
  return validateProvisionLabels(await request(`/v1/datasets/${dataset}/cvat/label-options`, { signal }));
}

export async function getEngagementLabelOptions(
  engagement: number, signal: AbortSignal,
): Promise<ProvisionLabelOptions> {
  return validateProvisionLabels(await request(`/v1/engagements/${engagement}/label-options`, { signal }));
}

export type AnnotationPartner = { id: number; name: string; members: PartnerMember[]; groups?: PartnerGroup[] };
export type EngagementImageStatistics = {
  delivered: number; assigned: number; accepted: number; rejected: number; unlabeled: number; unattributed: number;
};
export type AnnotatorImageStatistics = {
  assigned_images: number; accepted_images: number; rejected_images: number;
  returned_images: number; unlabeled_images: number;
  waiting_images: number; in_progress_images: number; untouched_images: number;
};
export type EngagementJob = {
  group_id: number | null; id: number; task_id: number; stage: string; state: string; assignee_id: number | null;
  images: number; worked: number; accepted: number; rejected: number; unlabeled: number | null;
  /** An acceptance reviewer already holds this job. */
  accepting: boolean };

export type EngagementWorkTime = {
  user_id: number; name: string; task_id: number; job_id: number;
  stage: "annotation" | "validation" | "acceptance" | "unclassified"; working_ms: number; last_seen: string;
};

export type EngagementPersonTime = Pick<EngagementWorkTime, "user_id" | "name" | "stage" | "working_ms" | "last_seen">;

type WorkTimePage = { items: EngagementWorkTime[]; total: number };

const invalidPersonTime = (row: EngagementPersonTime): boolean => (
  !row || !Number.isSafeInteger(row.user_id) || row.user_id <= 0 ||
  typeof row.name !== "string" || !row.name || !Number.isSafeInteger(row.working_ms) || row.working_ms < 0 ||
  !["annotation", "validation", "acceptance", "unclassified"].includes(row.stage) ||
  typeof row.last_seen !== "string" || !Number.isFinite(Date.parse(row.last_seen))
);

async function workTimePage(path: string, signal: AbortSignal): Promise<WorkTimePage & { total_working_ms: number }> {
  const result = await request<WorkTimePage & { total_working_ms: number }>(path, { signal });
  const invalidRow = (row: EngagementWorkTime): boolean => (
    invalidPersonTime(row) || ![row.task_id, row.job_id].every((value) => Number.isSafeInteger(value) && value > 0)
  );
  if (!result || !Number.isSafeInteger(result.total) || result.total < 0 ||
    !Array.isArray(result.items) || result.items.some(invalidRow)) {
    throw new Error(formatMessage("Phản hồi nhật ký thời gian không hợp lệ: {0}", [path]));
  }
  return result;
}

export function getEngagementActivity(
  id: number, days: number, page: number, signal: AbortSignal,
): Promise<WorkTimePage> {
  return workTimePage(`/v1/engagements/${id}/activity?days=${days}&page=${page}`, signal);
}

export async function getEngagementPeopleTime(
  id: number, days: number, signal: AbortSignal,
): Promise<EngagementPersonTime[]> {
  const path = `/v1/engagements/${id}/activity/people?days=${days}`;
  const result = await request<{ items: EngagementPersonTime[] }>(path, { signal });
  if (!Array.isArray(result?.items) || result.items.some(invalidPersonTime)) {
    throw new Error(formatMessage("Phản hồi nhật ký thời gian không hợp lệ: {0}", [path]));
  }
  return result.items;
}

export type DailyReportSettings = {
  enabled: boolean; send_at: string; recipient_ids: number[];
  last_sent_on: string | null; last_error: string; mail_configured: boolean;
  candidates: { id: number; username: string; email: string }[];
};
export function getDailyReport(id: number, signal: AbortSignal): Promise<DailyReportSettings> {
  return request(`/v1/engagements/${id}/daily-report`, { signal });
}
export function saveDailyReport(
  id: number, body: { enabled: boolean; send_at: string; recipient_ids: number[] },
): Promise<DailyReportSettings> {
  return request(`/v1/engagements/${id}/daily-report`, { method: "PUT", body: JSON.stringify(body) });
}
export function previewDailyReport(id: number, signal?: AbortSignal): Promise<{ subject: string; html: string }> {
  return request(`/v1/engagements/${id}/daily-report/preview`, { signal });
}
export function sendDailyReport(id: number): Promise<{ recipients: string[] }> {
  return request(`/v1/engagements/${id}/daily-report/send`, { method: "POST" });
}

export type PartnerSprint = {
  id: number; partner_id: number; partner_name: string; name: string;
  starts_on: string; ends_on: string; engagements: { id: number; name: string }[];
  state: "upcoming" | "active" | "ended";
  // Ended with no newer sprint: partner accounts are read-only and unfinished jobs went to acceptance.
  locked: boolean; handover: { jobs: number; at: string } | null;
};
export type SprintDraft = Pick<PartnerSprint, "partner_id" | "name" | "starts_on" | "ends_on"> & { engagement_ids: number[] };

export async function getPartnerSprints(signal: AbortSignal): Promise<PartnerSprint[]> {
  const rows = await request<PartnerSprint[]>("/v1/partner-sprints", { signal });
  const isId = (id: number): boolean => Number.isSafeInteger(id) && id > 0;
  const isDate = (date: string): boolean => typeof date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(Date.parse(date));
  if (!Array.isArray(rows) || rows.some((row) => (
    !row || !isId(row.id) || !isId(row.partner_id) || typeof row.name !== "string" || typeof row.partner_name !== "string" ||
    !isDate(row.starts_on) || !isDate(row.ends_on) || row.starts_on > row.ends_on ||
    !["upcoming", "active", "ended"].includes(row.state) || !Array.isArray(row.engagements) || typeof row.locked !== "boolean" ||
    (row.handover !== null && (!row.handover || !Number.isSafeInteger(row.handover.jobs) || typeof row.handover.at !== "string")) ||
    row.engagements.some((engagement) => !engagement || !isId(engagement.id) || typeof engagement.name !== "string")
  ))) {
    throw new Error(translate("Phản hồi danh sách Sprint không hợp lệ."));
  }
  return rows;
}

export function createPartnerSprint(draft: SprintDraft): Promise<{ id: number }> {
  return request("/v1/partner-sprints", { method: "POST", body: JSON.stringify(draft) });
}

export function updatePartnerSprint(id: number, draft: SprintDraft): Promise<{ id: number }> {
  return request(`/v1/partner-sprints/${id}`, { method: "PUT", body: JSON.stringify(draft) });
}

export async function getSprintActivity(
  id: number, page: number, signal: AbortSignal,
): Promise<WorkTimePage & { total_working_ms: number }> {
  const path = `/v1/partner-sprints/${id}/activity?page=${page}`;
  const result = await workTimePage(path, signal);
  if (!Number.isSafeInteger(result.total_working_ms) || result.total_working_ms < 0) {
    throw new Error(formatMessage("Phản hồi nhật ký thời gian không hợp lệ: {0}", [path]));
  }
  return result;
}
export type SprintPerformancePerson = {
  user_id: number; name: string; role: "administrator" | "reviewer" | "annotator" | "former"; group_id: number | null;
  working_ms: number; accepted: number; rejected: number; returned: number; unlabeled: number;
};
export type SprintPerformance = { groups: { id: number; name: string }[]; people: SprintPerformancePerson[] };

export async function getSprintPerformance(id: number, signal: AbortSignal): Promise<SprintPerformance> {
  const path = `/v1/partner-sprints/${id}/performance`;
  const result = await request<SprintPerformance>(path, { signal });
  const isId = (value: unknown): boolean => Number.isSafeInteger(value) && (value as number) > 0;
  const isCount = (value: unknown): boolean => Number.isSafeInteger(value) && (value as number) >= 0;
  const invalidPerson = (row: SprintPerformancePerson): boolean => (
    !row || !isId(row.user_id) || typeof row.name !== "string" ||
    !["administrator", "reviewer", "annotator", "former"].includes(row.role) ||
    (row.group_id !== null && !isId(row.group_id)) ||
    ![row.working_ms, row.accepted, row.rejected, row.returned, row.unlabeled].every(isCount)
  );
  if (!result || !Array.isArray(result.groups) || !Array.isArray(result.people) ||
    result.groups.some((group) => !group || !isId(group.id) || typeof group.name !== "string") ||
    result.people.some(invalidPerson)) {
    throw new Error(formatMessage("Phản hồi hiệu suất Sprint không hợp lệ: {0}", [path]));
  }
  return result;
}

export const auditCategories = ["auth", "data", "labels", "review", "access", "workflow", "system"] as const;
export type AuditCategory = typeof auditCategories[number];
export type AuditEntry = {
  key: string; at: string; source: "partner" | "review" | "hub" | "cvat"; category: AuditCategory; action: string;
  actor_id: number | null; actor_name: string; subject_id: number | null; subject_name: string;
  job_id: number | null; target: string; detail: Record<string, unknown>; ip: string | null; user_agent: string;
};
export type AuditPage = {
  items: AuditEntry[]; next_cursor: string | null; unavailable: string[]; scope: "all" | "partner" | "team" | "self";
};
export type AuditQuery = {
  start: string; end: string; category?: AuditCategory; actor?: number; job?: number; cursor?: string; limit?: number;
};

export type ViewPause = {
  user_id: number; name: string; reason: "unattended" | "bulk" | "automation"; paused_at: string; until: string;
};
/** Partner accounts whose image viewing the server paused; Hub administrators only. */
export async function getViewPauses(signal: AbortSignal): Promise<ViewPause[]> {
  return (await request<{ items: ViewPause[] }>("/v1/view-pauses", { signal })).items;
}
export function liftViewPause(userId: number): Promise<void> {
  return request(`/v1/view-pauses/${userId}`, { method: "DELETE" });
}

export type QuestionMessage = {
  id: number; author: string | null; staff: boolean; body: string; created_at: string;
};
export type Question = {
  id: number; dataset_id: string; dataset_name: string | null; task_id: number; job_id: number; frame: number;
  /** Region in image pixels as [x, y, ...]; empty for the whole image. */
  position: number[]; label: string; answered: boolean; shared: boolean; messages: QuestionMessage[];
};
export type JobQuestions = { items: Question[]; shared: Question[]; can_answer: boolean };
export type QuestionPage = {
  items: Question[]; total: number; waiting: number; datasets: { id: string; name: string; waiting: number }[];
};
export type QuestionState = "waiting" | "answered" | "shared";

export const QUESTION_PAGE = 10;

/** Null for a job without a Hub review team. */
export function getJobQuestions(jobId: number, signal: AbortSignal): Promise<JobQuestions | null> {
  return request(`/v1/cvat/jobs/${jobId}/questions`, { signal });
}
export function askQuestion(jobId: number, draft: {
  frame: number; position: number[]; label: string; body: string;
}): Promise<JobQuestions> {
  return request(`/v1/cvat/jobs/${jobId}/questions`, { method: "POST", body: JSON.stringify(draft) });
}
export function replyQuestion(id: number, body: string): Promise<Question> {
  return request(`/v1/questions/${id}/messages`, { method: "POST", body: JSON.stringify({ body }) });
}
export function updateQuestion(id: number, change: { shared?: boolean; answered?: boolean }): Promise<Question> {
  return request(`/v1/questions/${id}`, { method: "PUT", body: JSON.stringify(change) });
}
export function getQuestions(state: QuestionState, datasetId: string | null, page: number, signal: AbortSignal):
Promise<QuestionPage> {
  const query = new URLSearchParams({ state, offset: String((page - 1) * QUESTION_PAGE) });
  if (datasetId) query.set("dataset_id", datasetId);
  return request(`/v1/questions?${query}`, { signal });
}

export type JobAlert = {
  id: number; job_id: number; task_id: number; dataset_name: string; user_id: number; name: string;
  role: "annotator" | "reviewer";
  reasons: ("no_activity" | "script" | "ai_browser" | "unfocused" | "overwritten" | "few_opened")[];
  actions: number; opened: number; images: number; submitted_before_by: string | null; finished_at: string;
  stage: "annotation" | "validation" | "acceptance"; state: string;
  resolved_by: string | null; resolved_at: string | null;
};
export const JOB_ALERT_PAGE = 10;
/** Jobs finished by a script, an AI browser or another agent; Hub administrators only. */
export function getJobAlerts(resolved: boolean, page: number, signal: AbortSignal):
Promise<{ items: JobAlert[]; total: number }> {
  return request(`/v1/job-alerts?resolved=${resolved}&offset=${(page - 1) * JOB_ALERT_PAGE}`, { signal });
}
export function resolveJobAlerts(ids: number[]): Promise<{ resolved: number }> {
  return request("/v1/job-alerts/resolve", { method: "POST", body: JSON.stringify({ ids }) });
}

export async function getAuditLogs(query: AuditQuery, signal: AbortSignal): Promise<AuditPage> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) if (value !== undefined && value !== "") params.set(key, String(value));
  const path = `/v1/audit-logs?${params.toString()}`;
  const result = await request<AuditPage>(path, { signal });
  if (!result || !Array.isArray(result.items) || !Array.isArray(result.unavailable) ||
    (result.next_cursor !== null && typeof result.next_cursor !== "string") ||
    result.items.some((row) => !row || typeof row.key !== "string" || typeof row.action !== "string" ||
      Number.isNaN(Date.parse(row.at)) || !auditCategories.includes(row.category))) {
    throw new Error(formatMessage("Phản hồi nhật ký hệ thống không hợp lệ: {0}", ["/v1/audit-logs"]));
  }
  return result;
}

export async function getAuditPeople(signal: AbortSignal): Promise<{ id: number; name: string }[]> {
  return request("/v1/audit-logs/people", { signal });
}
export type DatasetEngagement = {
  provision: { state: string; error: string | null;
    configuration: { task: string; labels: string[]; target_jobs: number; images_per_job?: number | null } } | null;
  released_version: string | null; release_error: string; groups: PartnerGroup[]; can_manage_quota: boolean;
  id: number; dataset_id: string; dataset_name: string; partner_id: number; partner_name: string;
  image_stats: EngagementImageStatistics | null;
  closed: boolean; max_active_jobs: number; max_rejections: number;
  quotas: { user_id: number; max_active_jobs: number; max_rejections: number }[];
  members: (PartnerMember & { returned: number; worked: number; accepted: number;
    image_stats: AnnotatorImageStatistics | null })[]; jobs: EngagementJob[] };
export type EngagementPage = { admin: boolean; items: DatasetEngagement[];
  people: { id: number; name: string }[]; datasets: { id: string; name: string }[] };
export async function getEngagements(signal: AbortSignal): Promise<EngagementPage> {
  const page = await request<EngagementPage>("/v1/engagements", { signal });
  const imageKeys: (keyof EngagementImageStatistics)[] = [
    "delivered", "assigned", "accepted", "rejected", "unlabeled", "unattributed",
  ];
  const memberKeys: (keyof AnnotatorImageStatistics)[] = [
    "assigned_images", "accepted_images", "rejected_images", "returned_images", "unlabeled_images",
    "waiting_images", "in_progress_images", "untouched_images",
  ];
  const count = (value: number): boolean => Number.isSafeInteger(value) && value >= 0;
  if (!page || !Array.isArray(page.items) || page.items.some((item) => (
    !item || !Number.isSafeInteger(item.partner_id) || item.partner_id <= 0 || item.image_stats === undefined ||
    !Array.isArray(item.groups) || typeof item.can_manage_quota !== "boolean" ||
    (item.image_stats !== null && imageKeys.some((key) => !count(item.image_stats![key]))) ||
    !Array.isArray(item.members) || item.members.some((member) => !member || member.image_stats === undefined ||
      (member.image_stats !== null && memberKeys.some((key) => !count(member.image_stats![key])))) ||
    !Array.isArray(item.jobs) || item.jobs.some((job) => !job || (job.unlabeled !== null && !count(job.unlabeled)))
  ))) {
    throw new Error(translate("Thống kê ảnh đối tác không hợp lệ. Cập nhật backend, migration và UI cùng phiên bản."));
  }
  return page;
}
export function getAnnotationPartners(signal: AbortSignal): Promise<AnnotationPartner[]> {
  return request("/v1/partners", { signal });
}
export function createAnnotationPartner(
  name: string, members: { user_id: number; reviewer: boolean }[],
): Promise<AnnotationPartner[]> {
  return request("/v1/partners", { method: "POST", body: JSON.stringify({ name, members }) });
}
export function createEngagement(dataset_id: string, partner_id: number): Promise<EngagementPage> {
  return request("/v1/engagements", {
    method: "POST",
    body: JSON.stringify({
      dataset_id, partner_id, max_active_jobs: 3, max_rejections: 3,
    }),
  });
}
export function saveEngagementQuota(
  id: number, max_active_jobs: number, max_rejections: number,
): Promise<{ ok: boolean }> {
  return request(`/v1/engagements/${id}`, { method: "PUT", body: JSON.stringify({ max_active_jobs, max_rejections }) });
}
export function assignEngagementJob(id: number, job_id: number, user_id: number): Promise<{ ok: boolean }> {
  return request(`/v1/engagements/${id}`, { method: "POST", body: JSON.stringify({ job_id, user_id }) });
}

export function savePartnerPersonQuota(
  id: number, user_id: number, max_active_jobs: number, max_rejections: number,
): Promise<{ ok: boolean }> {
  return request(`/v1/engagements/${id}/quota`, { method: "PUT", body: JSON.stringify({ user_id, max_active_jobs, max_rejections }) });
}

export function closeEngagement(id: number): Promise<{ ok: boolean }> {
  return request(`/v1/engagements/${id}`, { method: "DELETE" });
}

export type PartnerAccount = { display_name: string; username: string; password: string; email: string };
export type PartnerTeam = { id: number; name: string; role: "administrator" | "reviewer" | "annotator";
  members: (PartnerMember & { active: boolean })[]; tasks: string[] };
export function getPartnerTeam(signal: AbortSignal): Promise<PartnerTeam> {
  return request("/v1/partner-portal/team", { signal });
}
export function createPartnerAccount(name: string, account: PartnerAccount): Promise<AnnotationPartner> {
  return request("/v1/partners/create-account", { method: "POST", body: JSON.stringify({ name, account }) });
}
export function createPartnerMember(account: PartnerAccount, reviewer: boolean): Promise<PartnerTeam> {
  return request("/v1/partner-portal/team", { method: "POST", body: JSON.stringify({ ...account, reviewer }) });
}
export async function resetPartnerMemberPassword(id: number, password: string): Promise<void> {
  const apiKey = getStoredApiKey();
  const response = await hubFetch(`/v1/partner-portal/team/${id}/password`, {
    method: "POST",
    body: JSON.stringify({ password }),
    headers: { "Content-Type": "application/json", ...(apiKey ? { "X-API-Key": apiKey } : {}) },
  });
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
  }
}
export async function deletePartnerMember(id: number): Promise<void> {
  const apiKey = getStoredApiKey();
  const response = await hubFetch(`/v1/partner-portal/team/${id}`, {
    method: "DELETE", headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
  }
}
export function provisionEngagement(
  id: number, task: string, labels: string[], target_jobs: number, images_per_job: number | null = null,
): Promise<{ state: string }> {
  return request(`/v1/engagements/${id}/provision`, {
    method: "POST",
    body: JSON.stringify({
      task, labels, target_jobs, images_per_job,
    }),
  });
}

export function createPartnerAdministrator(id: number, account: PartnerAccount): Promise<AnnotationPartner> {
  return request(`/v1/partners/${id}/administrator`, { method: "POST", body: JSON.stringify(account) });
}

export type PartnerGroup = {
  id: number; name: string; reviewer_ids: number[]; annotator_ids: number[]; active_jobs: number;
};
export type PartnerGroupDraft = Pick<PartnerGroup, "name" | "reviewer_ids" | "annotator_ids">;
export type RedistributionDraft = { job_ids: number[]; user_ids: number[]; images_per_job: number };
export type RedistributionPlan = {
  signature: string; images: number; protected_images: number; conflicts: string[];
  skipped: { job_id: number; images: number; reason: string }[];
  allocations: {
    task_id: number; user_id: number; group_id: number | null; sources: Record<string, number[]>; images: number;
  }[];
};
export type RedistributionResult = {
  operation_id: string; images: number; jobs: { job_id: number; task_id: number; user_id: number; images: number }[];
};
function validatePartnerGroups(page: { items: PartnerGroup[] }): { items: PartnerGroup[] } {
  if (!page || !Array.isArray(page.items) || page.items.some((group) => (
    !group || !Number.isSafeInteger(group.id) || group.id <= 0 || typeof group.name !== "string" || !group.name ||
    ![group.reviewer_ids, group.annotator_ids].every((ids) => Array.isArray(ids) &&
      ids.every((id) => Number.isSafeInteger(id) && id > 0)) ||
    !Number.isSafeInteger(group.active_jobs) || group.active_jobs < 0
  ))) throw new Error("Dữ liệu nhóm không hợp lệ. Kiểm tra phiên bản backend và migration.");
  return page;
}
export async function getPartnerGroups(signal: AbortSignal): Promise<{ items: PartnerGroup[] }> {
  return validatePartnerGroups(await request("/v1/partner-portal/groups", { signal }));
}
export async function savePartnerGroup(
  id: number | null, draft: PartnerGroupDraft,
): Promise<{ items: PartnerGroup[] }> {
  return validatePartnerGroups(await request(`/v1/partner-portal/groups${id === null ? "" : `/${id}`}`, {
    method: id === null ? "POST" : "PUT", body: JSON.stringify(draft),
  }));
}
export function deletePartnerGroup(id: number): Promise<{ items: PartnerGroup[] }> {
  return request(`/v1/partner-portal/groups/${id}`, { method: "DELETE" });
}
export function bindPartnerGroup(
  id: number, group_id: number, job_ids: number[], auto_assign = false,
): Promise<{ ok: boolean; assigned: number }> {
  return request(`/v1/engagements/${id}/groups`, {
    method: "POST", body: JSON.stringify({ group_id, job_ids, auto_assign }),
  });
}
export async function previewRedistribution(id: number, draft: RedistributionDraft): Promise<RedistributionPlan> {
  const plan = await request<RedistributionPlan>(`/v1/engagements/${id}/redistribution/preview`, {
    method: "POST", body: JSON.stringify(draft),
  });
  const count = (value: number): boolean => Number.isSafeInteger(value) && value >= 0;
  if (!plan || !/^[a-f0-9]{64}$/.test(plan.signature) || !count(plan.images) || !count(plan.protected_images) ||
    !Array.isArray(plan.conflicts) || plan.conflicts.some((message) => typeof message !== "string") ||
    !Array.isArray(plan.allocations) || plan.allocations.some((entry) => !count(entry.images) || entry.images === 0 ||
      !Number.isSafeInteger(entry.task_id) || entry.task_id <= 0 ||
      !Number.isSafeInteger(entry.user_id) || entry.user_id <= 0 ||
      !entry.sources || Object.values(entry.sources).some((frames) => (
    !Array.isArray(frames) || frames.some((frame) => !count(frame))
  ))) ||
    !Array.isArray(plan.skipped) || plan.skipped.some((entry) => !count(entry.images) || typeof entry.reason !== "string")) {
    throw new Error("Kết quả xem trước không hợp lệ. Chưa chuyển ảnh nào.");
  }
  return plan;
}
export async function redistributePartnerJobs(
  id: number, draft: RedistributionDraft, signature: string, operation_id: string,
): Promise<RedistributionResult> {
  const result = await request<RedistributionResult>(`/v1/engagements/${id}/redistribution`, {
    method: "POST", body: JSON.stringify({ ...draft, signature, operation_id }),
  });
  if (!result || result.operation_id !== operation_id || !Number.isSafeInteger(result.images) ||
    !Array.isArray(result.jobs) || result.jobs.some((job) => ![job.job_id, job.task_id, job.user_id, job.images]
    .every((value) => Number.isSafeInteger(value) && value > 0))) {
    throw new Error("Phản hồi chia job không hợp lệ. Giữ nguyên cửa sổ và thử lại để lấy kết quả thao tác.");
  }
  return result;
}

export interface ExampleBox { label: string; box: [number, number, number, number]; content?: string }
export interface ExamplePage { id: string; stem: string; width: number; height: number; boxes: ExampleBox[] }
export interface ExampleLibrary {
  can_edit: boolean; dataset_name: string; example: { id: string; name: string } | null;
  labels: { name: string; count: number; in_dataset: boolean }[];
  pages: ExamplePage[];
}

const examplesPath = (datasetId: string): string => `/v1/datasets/${encodeURIComponent(datasetId)}/examples`;

export function getExampleLibrary(datasetId: string, signal?: AbortSignal): Promise<ExampleLibrary> {
  return request(examplesPath(datasetId), { signal });
}
export function getExamplePage(datasetId: string, id: string, signal?: AbortSignal): Promise<ExamplePage> {
  return request(`${examplesPath(datasetId)}/${id}`, { signal });
}
/** Same-origin image URL; the session cookie authorises it, so it works in <img>. */
export function exampleImageUrl(datasetId: string, id: string, original = false): string {
  return `/api/dataset-hub${examplesPath(datasetId)}/${id}/image${original ? "?variant=original" : ""}`;
}
/** Hub administrators only: choose another dataset as this dataset's example library, or none. */
export function setExampleDataset(datasetId: string, exampleDatasetId: string | null): Promise<ExampleLibrary> {
  return request(examplesPath(datasetId), {
    method: "PUT", body: JSON.stringify({ example_dataset_id: exampleDatasetId }),
  });
}

// ── Nghiệm thu ──────────────────────────────────────────────────────────────
export type AcceptanceJob = {
  id: number; task_id: number; images: number; state: string; annotator: number | null;
  validator: number | null; reviewer: number | null; updated: string;
};
export type AcceptanceSampleItem = {
  index: number; job: number; frame: number; task_id: number | null; content_sha256: string | null;
  annotator: number | null; verdict: "passed" | "failed" | null; note: string; fingerprint: string | null;
};
export type AcceptanceSample = {
  id: number; created_at: string; jobs: number[]; open_jobs: number[]; items: AcceptanceSampleItem[];
  passed: number; failed: number; pending: number;
};
export type AcceptanceReviewer = {
  id: number; name: string; role: "admin" | "editor"; has_email: boolean; auto_assign: boolean;
  open_jobs: number; open_images: number; completed_jobs: number;
};
export type AcceptanceDesk = {
  engagement_id: number; dataset_id: string; me: number; superuser: boolean; can_manage: boolean; auto_assign: boolean;
  mail_ready: boolean; reviewers: AcceptanceReviewer[]; candidates: { id: number; name: string; role: "admin" | "editor" }[];
  people: Record<string, string>;
  unassigned_jobs: number; completed_jobs: number; returned_jobs: number;
  jobs: AcceptanceJob[]; sample: AcceptanceSample | null;
};
export type AcceptanceResult = { job: number; ok: boolean; error: string | null };
export type AcceptedJob = {
  id: number; task_id: number; images: number; annotator: number | null; validator: number | null;
  accepted_by: number | null; accepted_at: string; via: "sample" | "mcp" | "cvat"; note: string;
  /** Images the acceptor opened through MCP; null when that was not recorded. */
  viewed: number | null;
};
export function getAcceptedJobs(
  id: number, signal: AbortSignal,
): Promise<{ jobs: AcceptedJob[]; people: Record<string, string> }> {
  return request(`/v1/engagements/${id}/acceptance/accepted`, { signal });
}
export type ReturnedJob = {
  id: number; task_id: number; images: number; annotator: number | null; stage: string; state: string;
  returned_by: number | null; returned_at: string; via: AcceptedJob["via"]; notes: { frame: number | null; text: string }[];
};
export function getReturnedJobs(
  id: number, signal: AbortSignal,
): Promise<{ jobs: ReturnedJob[]; people: Record<string, string> }> {
  return request(`/v1/engagements/${id}/acceptance/returned`, { signal });
}
const acceptancePath = (id: number): string => `/v1/engagements/${id}/acceptance`;
export function getAcceptanceDesk(id: number, signal: AbortSignal): Promise<AcceptanceDesk> {
  return request(acceptancePath(id), { signal });
}
export type AcceptanceDeskEngagement = Pick<DatasetEngagement, "id" | "dataset_id" | "dataset_name" | "partner_name" | "closed">;
export function getMyAcceptanceDesks(signal: AbortSignal): Promise<{ items: AcceptanceDeskEngagement[] }> {
  return request("/v1/acceptance/desks", { signal });
}
export type AcceptanceGuidePreview = { subject: string; html: string; missing_email: string[] };
export type AcceptanceGuideSent = {
  sent: { id: number; name: string; email: string }[]; failed: { id: number; name: string; error: string }[];
};
export function previewAcceptanceGuide(id: number, recipients: number[]): Promise<AcceptanceGuidePreview> {
  return request(`${acceptancePath(id)}/guide`, {
    method: "POST", body: JSON.stringify({ recipient_ids: recipients, preview: true }),
  });
}
export function sendAcceptanceGuide(id: number, recipients: number[]): Promise<AcceptanceGuideSent> {
  return request(`${acceptancePath(id)}/guide`, { method: "POST", body: JSON.stringify({ recipient_ids: recipients }) });
}
export function saveAcceptancePool(
  id: number, reviewers: number[], autoAssign: boolean, manualOnly: number[],
): Promise<AcceptanceDesk> {
  return request(acceptancePath(id), {
    method: "PUT", body: JSON.stringify({ reviewers, auto_assign: autoAssign, manual_only: manualOnly }),
  });
}
export function distributeAcceptance(
  id: number, mode: "equal" | "counts", counts: { user_id: number; jobs: number }[],
): Promise<AcceptanceDesk> {
  return request(`${acceptancePath(id)}/distribute`, { method: "POST", body: JSON.stringify({ mode, counts }) });
}
export function transferAcceptanceJobs(id: number, jobIds: number[], userId: number): Promise<AcceptanceDesk> {
  return request(`${acceptancePath(id)}/transfer`, {
    method: "POST", body: JSON.stringify({ job_ids: jobIds, user_id: userId }),
  });
}
export function createAcceptanceSample(
  id: number, jobIds: number[] | null, percent: number, minimum: number,
): Promise<AcceptanceDesk> {
  return request(`${acceptancePath(id)}/samples`, {
    method: "POST", body: JSON.stringify({ job_ids: jobIds, percent, minimum }),
  });
}
export function markAcceptanceSample(
  id: number, sample: number, item: number, verdict: "passed" | "failed" | null, note: string,
): Promise<AcceptanceSample> {
  return request(`${acceptancePath(id)}/samples/${sample}`, {
    method: "PATCH", body: JSON.stringify({ item, verdict, note }),
  });
}
export function cancelAcceptanceSample(id: number, sample: number): Promise<AcceptanceDesk> {
  return request(`${acceptancePath(id)}/samples/${sample}`, { method: "DELETE" });
}
export function acceptSampleJobs(
  id: number, sample: number, jobIds: number[],
): Promise<{ results: AcceptanceResult[] }> {
  return request(`${acceptancePath(id)}/samples/${sample}/accept`, {
    method: "POST", body: JSON.stringify({ job_ids: jobIds }),
  });
}
export function returnSampleJob(id: number, sample: number, jobId: number): Promise<AcceptanceSample> {
  return request(`${acceptancePath(id)}/samples/${sample}/return`, {
    method: "POST", body: JSON.stringify({ job_id: jobId }),
  });
}

// ── Temporary MCP tokens (profile page) ─────────────────────────────────────────────────────────────

export type McpToken = {
  token_id: string; label: string; created_at: string; expires_at: string; last_used_at: string | null;
};
export type McpTokenList = { eligible: boolean; lifetime_days: number; max_active: number; tokens: McpToken[] };
export type McpTokenCreated = McpToken & { token: string; mcp_url: string };

export function getMcpTokens(signal?: AbortSignal): Promise<McpTokenList> {
  return request("/v1/me/mcp-tokens", { signal });
}

export function createMcpToken(label: string): Promise<McpTokenCreated> {
  return request("/v1/me/mcp-tokens", { method: "POST", body: JSON.stringify({ label }) });
}

export async function revokeMcpToken(id: string): Promise<void> {
  const apiKey = getStoredApiKey();
  const response = await hubFetch(`/v1/me/mcp-tokens/${encodeURIComponent(id)}`, {
    method: "DELETE", headers: apiKey ? { "X-API-Key": apiKey } : {},
  });
  if (!response.ok) {
    throw new ApiError(response.status, await responseErrorMessage(response));
  }
}
