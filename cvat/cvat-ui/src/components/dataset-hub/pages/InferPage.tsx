import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import { useHistory, useLocation } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Drawer, Input, InputNumber, Segmented, Select, Tag,
} from "antd";
import {
  ApiOutlined, CheckCircleOutlined, CloudServerOutlined, DatabaseOutlined, DeleteOutlined, ExperimentOutlined,
  PlayCircleOutlined, PlusOutlined,
  PoweroffOutlined, ReloadOutlined, SettingOutlined,
} from "@ant-design/icons";
import DatasetTabHeader from "../components/DatasetTabHeader";
import { useCurrentUser } from "../api/useCurrentUser";
import {
  deleteIvpDeployment, deployIvpModel, getInferEndpoints, getIvpClusters, getIvpDeployments, getIvpModels,
  getIvpTemplates, getTrainingDefaults,
  inferEndpoint, inferIvpModel, startIvpDeployment, stopIvpDeployment,
} from "../api/client";
import type {
  DeployRequest, InferResult, InferTask, IvpDeployment,
} from "../api/client";
import InferPlayground from "./InferPlayground";
import InferReview from "./InferReview";
import IvpResources, { clusterGpus, gpuProfileLabel } from "./IvpResources";
import "../components/management-pages.css";
import "./training.css";
import "./infer.css";

const TASK_LABELS: Record<InferTask, string> = {
  "question-answering": translate("Hỏi đáp · Text / VQA"),
  "object-detection": translate("Object Detection · Box"),
  "text-detection": translate("Text Detection · Box"),
  "document-layout": translate("Document Parsing · Box"),
};

function remembered(key: string): string {
  try { return localStorage.getItem(key) ?? ""; } catch { return ""; }
}

function remember(key: string, value: string): void {
  try { localStorage.setItem(key, value); } catch { /* Trình duyệt chặn bộ nhớ: chỉ mất phần ghi nhớ. */ }
}

function DeployForm({ repository, revision, onDeployed }: {
  repository: string; revision: string; onDeployed: (deployment: IvpDeployment) => void;
}): React.JSX.Element {
  const cache = useQueryClient();
  const models = useQuery({ queryKey: ["mlops", "models"], queryFn: getIvpModels, retry: false });
  const templates = useQuery({ queryKey: ["mlops", "templates"], queryFn: getIvpTemplates, retry: false });
  const clusters = useQuery({ queryKey: ["mlops", "clusters"], queryFn: getIvpClusters, retry: false });
  const [body, setBody] = useState<DeployRequest>({
    repository,
    revision_id: revision,
    name: "",
    template_id: "",
    cluster_id: "",
    cpu_request: 1,
    cpu_limit: 1,
    memory_request: 1,
    memory_limit: 1,
    gpu_type: null,
    gpu_profile: "",
    gpu_limit: null,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const revisions = models.data?.find((model) => model.repository === body.repository)?.revisions.filter((item) => item.status === "COMPLETED") ?? [];
  const cluster = clusters.data?.find((item) => item.id === body.cluster_id);
  const gpuResources = cluster ? clusterGpus(cluster) : [];
  const gpuTypes = [...new Set(gpuResources.map((item) => item.type))];
  const gpu = gpuResources.find((item) => item.type === body.gpu_type && item.profile === body.gpu_profile);
  const replicas = templates.data?.find((item) => item.id === body.template_id)?.replicas;
  const needsGpu = (body.gpu_limit ?? 0) > 0;
  const gpuUnavailable = needsGpu && (!gpu || gpu.free === null || !replicas || body.gpu_limit! * replicas > gpu.free);
  async function submit(): Promise<void> {
    setBusy(true); setError("");
    try {
      const result = await deployIvpModel(body);
      await cache.invalidateQueries({ queryKey: ["mlops"] });
      onDeployed(result);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }
  return <form className="infer-form infer-deploy-form" data-testid="infer-deploy-form" onSubmit={(event) => {
    event.preventDefault(); void submit();
  }}>
    {(models.error || templates.error || clusters.error) && <Alert type="error" showIcon message={
      models.error?.message ?? templates.error?.message ?? clusters.error?.message} />}
    <h3 className="infer-deploy-heading">{translate("1. Phiên bản model")}</h3>
    <label htmlFor="infer-repository">{translate("Model")}<Select id="infer-repository" data-testid="infer-repository" showSearch
      value={body.repository || undefined} loading={models.isPending} options={models.data?.map((item) => ({
        value:
         item.repository,
        label: item.repository,
      }))}
      onChange={(value: string) => setBody({ ...body, repository: value, revision_id: "" })} /></label>
    <label htmlFor="infer-revision">{translate("Revision")}<Select id="infer-revision" data-testid="infer-revision" value={
      body.revision_id || undefined}
    options={revisions.map((item) => ({ value: item.revision_id, label: item.revision_id }))}
    onChange={(value: string) => setBody({ ...body, revision_id: value })} /></label>
    <h3 className="infer-deploy-heading">{translate("2. Runtime và cụm triển khai")}</h3>
    <label htmlFor="infer-deploy-template">{translate("Mẫu triển khai IVP")}<Select id="infer-deploy-template" data-testid=
      "infer-deploy-template" value={body.template_id || undefined}
    options={templates.data?.filter((item) => item.openai_compatible).map((item) => ({
      value: item.id,
      label:
         item.name,
    }))}
    onChange={(value: string) => {
      const template = templates.data?.find((item) => item.id === value);
      if (template) {
        setBody({
          ...body,
          template_id: value,
          cpu_request: template.cpu_request,
          cpu_limit: template.cpu_limit,
          memory_request: template.memory_request,
          memory_limit: template.memory_limit,
          gpu_type: null,
          gpu_profile: "",
          gpu_limit: template.gpu_limit,
        });
      }
    }} /></label>
    <label htmlFor="infer-cluster">{translate("Cluster")}<Select id="infer-cluster" data-testid="infer-cluster" value={
      body.cluster_id || undefined}
    loading={clusters.isPending} options={clusters.data?.map((item) => ({
      value: item.id,
      label: item.name,
      disabled: !item.is_active,
    }))}
    onChange={(value: string) => setBody({
      ...body, cluster_id: value, gpu_type: null, gpu_profile: "",
    })} /></label>
    {cluster && <details className="infer-advanced"><summary data-testid=
      "infer-deploy-resources-toggle"><DatabaseOutlined aria-hidden="true" />{` ${translate("Xem tài nguyên cụm")}`}</summary>
    <IvpResources clusters={[cluster]} /></details>}
    {body.template_id && <fieldset className="infer-form" disabled={busy}>
      <legend>{`${translate("Tài nguyên mỗi replica ·")} `}{replicas}{` ${translate("replica")}`}</legend>
      <div className="infer-parameters">
        {([
          ["cpu_request", translate("CPU yêu cầu (core)")], ["cpu_limit", translate("CPU tối đa (core)")],
          ["memory_request", translate("RAM yêu cầu (GiB)")], ["memory_limit", translate("RAM tối đa (GiB)")],
        ] as const).map(([key, label]) => <label key={key} htmlFor={`infer-${key}`}>{label}
          <InputNumber id={`infer-${key}`} data-testid={`infer-${key}`} min={0.1} step={0.1} value={body[key]}
            onChange={(value) => { if (value !== null) setBody({ ...body, [key]: value }); }} /></label>)}
      </div>
      <label htmlFor="infer-gpu-type">{translate("Loại GPU")}<Select id="infer-gpu-type" data-testid="infer-gpu-type" value={
        body.gpu_type ?? undefined}
      disabled={!cluster || !needsGpu} placeholder={translate("Chọn GPU của cụm")}
      options={gpuTypes.map((type) => ({ value: type, label: type }))}
      onChange={(value: string) => setBody({ ...body, gpu_type: value, gpu_profile: "" })} /></label>
      <label htmlFor="infer-gpu-profile">{translate("GPU profile")}<Select id="infer-gpu-profile" data-testid="infer-gpu-profile"
        value={body.gpu_profile || undefined}
        disabled={!body.gpu_type || !needsGpu} placeholder={translate("Chọn nguyên card hoặc phần MIG còn trống")}
        options={gpuResources.filter((item) => item.type === body.gpu_type).map((item) => ({
          value: item.profile,
          label: `${gpuProfileLabel(item.profile)} · ${item.free === null ? translate("chưa có số liệu") :
            formatMessage("{0}/{1} trống", [String(item.free), String(item.total)])}`,
          disabled: item.free === null || item.free === 0,
        }))}
        onChange={(value: string) => setBody({ ...body, gpu_profile: value })} /></label>
      <label htmlFor="infer-gpu-limit">{translate("Số GPU")}<InputNumber id="infer-gpu-limit" data-testid="infer-gpu-limit" min={0}
        precision={0}
        value={body.gpu_limit} onChange={(value) => {
          if (value !== null) {
            setBody({
              ...body,
              gpu_limit: value,
              gpu_type: value === 0 ? null : body.gpu_type,
              gpu_profile: value === 0 ? "nvidia.com/gpu" : needsGpu ? body.gpu_profile : "",
            });
          }
        }} /></label>
      {(body.cpu_request > body.cpu_limit || body.memory_request > body.memory_limit) &&
        <Alert type="error" message={translate("Tài nguyên yêu cầu không được lớn hơn giới hạn tối đa.")} />}
      {needsGpu && cluster && gpuUnavailable && <Alert type="warning" data-testid="infer-gpu-warning"
        message={gpu && gpu.free !== null ? formatMessage("Cần {0} GPU cho {1} replica; profile chỉ còn {2} trống.", [String(body.gpu_limit! * (replicas ??
           0)), String(replicas), String(gpu.free)]) :
          translate("Chọn loại GPU và profile còn trống của cụm.")} />}
    </fieldset>}
    <h3 className="infer-deploy-heading">{translate("3. Tạo deployment")}</h3>
    <label htmlFor="infer-deploy-name">{translate("Tên deployment")}<Input id="infer-deploy-name" data-testid="infer-deploy-name"
      value={body.name}
      placeholder="hoa-don-v2" maxLength={120} onChange={(event) => setBody({ ...body, name: event.target.value })}
    /></label>
    {error && <Alert type="error" showIcon message={error} />}
    <Button type="primary" htmlType="submit" data-testid="infer-deploy-submit" loading={busy}
      disabled={!body.repository || !body.revision_id || !body.template_id || !body.cluster_id || gpuUnavailable ||
         body.cpu_request > body.cpu_limit || body.memory_request > body.memory_limit ||
         !/^[a-z0-9][a-z0-9-]*$/.test(body.name)}>{translate("Triển khai")}</Button>
  </form>;
}

export default function InferPage(): React.JSX.Element {
  const user = useCurrentUser();
  const history = useHistory();
  const params = new URLSearchParams(useLocation().search);
  const selected = params.get("deployment") ?? "";
  const repository = params.get("repository") ?? "";
  const revision = params.get("revision") ?? "";
  const presetName = params.get("endpoint") ?? "";
  const cache = useQueryClient();
  const deployments = useQuery({
    queryKey: ["mlops", "deployments"],
    queryFn: getIvpDeployments,
    enabled: !!user?.is_admin,
    retry: false,
    refetchInterval: 10000,
  });
  const clusters = useQuery({
    queryKey: ["mlops", "clusters"],
    queryFn: getIvpClusters,
    enabled: !!user?.is_admin,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const endpoints = useQuery({
    queryKey: ["mlops", "endpoints"],
    queryFn: getInferEndpoints,
    enabled: !!user?.is_admin,
    retry: false,
    staleTime: Infinity,
  });
  const [mode, setMode] = useState<"ivp" | "endpoint">(params.has("endpoint") ? "endpoint" : "ivp");
  const [endpointUrl, setEndpointUrl] = useState(() => remembered("dh-infer-endpoint-url"));
  const [endpointModel, setEndpointModel] = useState(() => remembered("dh-infer-endpoint-model"));
  const [apiKey, setApiKey] = useState("");
  const [creating, setCreating] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [task, setTask] = useState<InferTask>("question-answering");
  const defaults = useQuery({
    queryKey: ["training", "defaults"], queryFn: getTrainingDefaults, enabled: !!user?.is_admin, staleTime: Infinity,
  });
  const [maxTokens, setMaxTokens] = useState(512);
  const [temperature, setTemperature] = useState(0);
  // The playground reports whether its queue runs, so the model and prompt stay fixed meanwhile.
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const start = useMutation({ mutationFn: startIvpDeployment, onSuccess: deploymentUpdated });
  const stop = useMutation({ mutationFn: stopIvpDeployment, onSuccess: deploymentUpdated });
  const controlling = start.isPending || stop.isPending;
  const controlsDisabled = busy || deleting || controlling || !!deployments.error;
  const deployment = deployments.data?.find((item) => item.id === selected);
  const preset = presetName ? endpoints.data?.find((item) => item.name === presetName) : undefined;
  const endpointReady = presetName ? !!preset : /^https?:\/\/\S+$/.test(endpointUrl.trim()) && !!endpointModel.trim();
  const ready = mode === "endpoint" ? endpointReady : deployment?.status === "RUNNING" && deployment.openai_compatible;
  // Review of saved batch runs is the default; the one-shot test keeps IVP deployments and is where deep links land.
  const view = params.get("view") === "playground" || (!params.has("view") && params.has("deployment")) ?
    "playground" : "review";
  useEffect(() => {
    // Preset quyết định bài toán, prompt và số token; người dùng vẫn sửa được sau đó.
    if (!preset) return;
    if (preset.task) setTask(preset.task);
    if (preset.prompt) setPrompt(preset.prompt);
    if (preset.max_tokens) setMaxTokens(preset.max_tokens);
  }, [preset?.name]);
  async function deploymentUpdated(updated: IvpDeployment): Promise<void> {
    cache.setQueryData<IvpDeployment[]>(["mlops", "deployments"], (items) => items?.map((item) => (item.id === updated.id ? updated : item)));
    await Promise.all([
      cache.invalidateQueries({ queryKey: ["mlops", "deployments"] }),
      cache.invalidateQueries({ queryKey: ["mlops", "clusters"] }),
    ]);
  }
  function navigate(changes: Record<string, string | null>): void {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value === null) next.delete(key); else next.set(key, value);
    }
    const search = next.toString();
    history.replace(search ? `/infer?${search}` : "/infer");
  }
  function switchMode(next: "ivp" | "endpoint"): void {
    setMode(next);
    navigate({ endpoint: next === "endpoint" ? "" : null, deployment: null });
  }
  function selectPreset(name: string): void {
    navigate({ endpoint: name, deployment: null });
  }
  function select(id: string): void {
    setDeleteError("");
    start.reset(); stop.reset();
    navigate({ deployment: id || null, endpoint: null });
  }
  async function removeDeployment(): Promise<void> {
    setDeleting(true); setDeleteError("");
    try {
      await deleteIvpDeployment(selected);
      cache.setQueryData<IvpDeployment[]>(["mlops", "deployments"], (items) => items?.filter((item) => item.id !== selected));
      select("");
      await cache.invalidateQueries({ queryKey: ["mlops"] });
    } catch (reason) { setDeleteError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setDeleting(false);
    }
  }
  async function runInfer(image: string | null): Promise<InferResult> {
    const body = {
      task, prompt, image, max_tokens: maxTokens, temperature,
    };
    if (mode === "endpoint") {
      return inferEndpoint({
        ...body,
        preset: preset?.name ?? null,
        url: preset ? null : endpointUrl.trim(),
        model: preset ? null : endpointModel.trim(),
        api_key: preset ? null : apiKey || null,
      });
    }
    const result = await inferIvpModel(selected, body);
    void cache.invalidateQueries({ queryKey: ["mlops", "publications"] });
    return result;
  }
  if (!user) return <p role="status">{translate("Đang tải tài khoản…")}</p>;
  if (!user.is_admin) return <Alert type="info" message={translate("Infer hiện dành cho Admin Hub sử dụng kết nối IVP chung.")} />;
  const taskFields = <>
    <label htmlFor="infer-task">{translate("Bài toán")}<select id="infer-task" data-testid="infer-task" value={task} disabled={
      busy || defaults.isPending || !!defaults.error}
    onChange={(event) => {
      const next = event.target.value as InferTask; setTask(next);
      const prompts = {
        "question-answering": "",
        "document-layout": defaults.data!.layout_prompt,
        "object-detection": defaults.data!.detection_prompt,
        "text-detection": defaults.data!.text_detection_prompt,
      };
      setPrompt(prompts[next]);
    }}>
      {Object.entries(TASK_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    {defaults.error && <Alert type="error" message={defaults.error.message} />}
    {task !== "question-answering" && <details className=
      "infer-response-schema"><summary>{translate("Định dạng kết quả box")}</summary>
      <p className="training-hint">{translate("Model trả về JSON [")}{"{"}"label":"Paragraph","bbox_2d":[x1,y1,x2,y2]{
        "}"}{translate("] hoặc HTML các khối <div data-bbox=\"x1 y1 x2 y2\" data-label=\"Paragraph\">…</div>, tọa độ chuẩn hoá 0–1000.")}</p></details>}
    <label htmlFor="infer-prompt">{translate("Prompt")}<Input.TextArea id="infer-prompt" data-testid="infer-prompt" rows={5}
      maxLength={16000}
      value={prompt} disabled={busy} onChange={(event) => setPrompt(event.target.value)} placeholder=
        {translate("Ví dụ: Trích xuất các trường thông tin trong ảnh hoá đơn.")} /></label>
  </>;
  const parameters = <details className="infer-advanced"><summary data-testid=
    "infer-parameters-toggle"><SettingOutlined aria-hidden="true" />{` ${translate("Tham số sinh")}`}<span>{maxTokens}{` ${translate("token ·")} `}{temperature}{` ${translate("temperature")}`}</span></summary><div className="infer-parameters">
    <label htmlFor="infer-max-tokens">{translate("Token tối đa")}<InputNumber id="infer-max-tokens" min={1} max={32768} value={
      maxTokens} disabled={busy}
    onChange={(value) => { if (value !== null) setMaxTokens(value); }} /></label>
    <label htmlFor="infer-temperature">{translate("Temperature")}<InputNumber id="infer-temperature" min={0} max={2} step={0.1}
      value={temperature} disabled={busy}
      onChange={(value) => { if (value !== null) setTemperature(value); }} /></label>
  </div></details>;
  const endpointFields = <>
    <div className="infer-endpoint-fields">
      <label htmlFor="infer-endpoint-preset">{translate("Preset")}<Select id="infer-endpoint-preset" data-testid=
        "infer-endpoint-preset" value={presetName}
      loading={endpoints.isPending} disabled={busy} options={[{ value: "", label: translate("Tuỳ chỉnh") },
        ...(endpoints.data ?? []).map((item) => ({ value: item.name, label: item.name }))]} onChange={
        selectPreset} /></label>
      <label htmlFor="infer-endpoint-key">{translate("API key")}<Input.Password id="infer-endpoint-key" data-testid=
        "infer-endpoint-key" autoComplete="off"
      value={preset ? "" : apiKey} disabled={busy || !!presetName} maxLength={4096}
      placeholder={presetName ? translate("Cấu hình trên server") : translate("Không bắt buộc · không lưu")} onChange={(event) => setApiKey(event.target.value)} /></label>
      <label htmlFor="infer-endpoint-url">URL<Input id="infer-endpoint-url" data-testid="infer-endpoint-url" value={
        preset ? preset.url : endpointUrl}
      disabled={busy || !!presetName} maxLength={2000} placeholder={translate("https://host hoặc https://host/v1")}
      onChange={(event) => {
        setEndpointUrl(event.target.value); remember("dh-infer-endpoint-url",
          event.target.value);
      }} /></label>
      <label htmlFor="infer-endpoint-model">{translate("Model")}<Input id="infer-endpoint-model" data-testid=
        "infer-endpoint-model" value={preset ? preset.model : endpointModel}
      disabled={busy || !!presetName} maxLength={200} placeholder={translate("Tên model của server, ví dụ trong GET /v1/models")}
      onChange={(event) => {
        setEndpointModel(event.target.value); remember("dh-infer-endpoint-model",
          event.target.value);
      }} /></label>
    </div>
    {endpoints.error && <Alert type="error" showIcon data-testid="infer-endpoints-error" message={
      endpoints.error.message} />}
    {presetName && endpoints.data && !preset && <Alert type="warning" showIcon message={
      formatMessage("Không có preset \"{0}\" trong INFER_ENDPOINTS.", [String(presetName)])} />}
  </>;
  const batchEndpoint = !endpointReady ? null : preset ? { preset: preset.name, url: null, model: null } :
    { preset: null, url: endpointUrl.trim(), model: endpointModel.trim() };
  return <main className={`hub-management-page training-page infer-page${view === "review" ? " infer-page-review" :
    ""}`} data-testid="infer-page">
    <DatasetTabHeader title={translate("Infer")} description={null}
      actions={<><Button icon={<ReloadOutlined />} data-testid="infer-refresh" onClick={() => {
        void cache.invalidateQueries({ queryKey: ["mlops"] });
      }}>{translate("Làm mới")}</Button>
      {view === "playground" && <Button icon={<PlusOutlined />} data-testid="infer-create" disabled={
        controlsDisabled || deployments.isPending}
      onClick={() => setCreating(true)}>{translate("Triển khai model")}</Button>}</>} />
    <Segmented value={view} className="infer-view-tabs" data-testid="infer-view" aria-label={translate("Chế độ")}
      options={[{ value: "review", label: translate("Duyệt kết quả"), icon: <CheckCircleOutlined /> }, {
        value: "playground",
        label: translate("Playground"),
        icon: <ExperimentOutlined />,
      }]}
      disabled={busy} onChange={(value) => navigate({ view: value === "playground" ? "playground" : "review" })} />
    {view === "playground" ? <>
      {mode === "ivp" && deployments.error && <Alert data-testid="infer-connection-error" type="error" showIcon
        message={translate("Không đọc được deployment từ IVP")}
        description={deployments.error.message} />}
      {mode === "ivp" && repository && !selected && <Alert type="info" message={formatMessage("{0} · revision {1}", [String(repository), String(revision)])}
        description={translate("Bấm Triển khai model hoặc chọn deployment đang chạy đúng revision này để test.")} />}
      <section className="training-card infer-model-card" aria-labelledby="infer-model-heading">
        <div className="infer-panel-heading"><span className="infer-panel-icon"><DatabaseOutlined aria-hidden=
          "true" /></span>
        <div><h3 id="infer-model-heading">{translate("Model triển khai")}</h3></div>
        {mode === "ivp" && deployments.data && <span className="infer-heading-meta">{
          deployments.data.filter((item) => item.status === "RUNNING" &&
             item.openai_compatible).length}{` ${translate("sẵn sàng")}`}</span>}
        {mode === "endpoint" && endpoints.data && <span className="infer-heading-meta">{
          endpoints.data.length}{` ${translate("preset")}`}</span>}
        </div>
        <Segmented block value={mode} disabled={busy} aria-label={translate("Nguồn model")} data-testid="infer-mode"
          options={[{ value: "ivp", label: translate("Deployment IVP"), icon: <CloudServerOutlined /> }, {
            value: "endpoint",
            label: translate("Custom Endpoint"),
            icon: <ApiOutlined />,
          }]}
          onChange={(value) => switchMode(value as "ivp" | "endpoint")} />
        {mode === "endpoint" ? endpointFields : <>
          <label className="infer-model-select" htmlFor="infer-deployment">{translate("Deployment")}<Select id="infer-deployment"
            data-testid="infer-deployment"
            value={selected || undefined} loading={deployments.isPending} disabled={controlsDisabled} placeholder=
              {translate("Chọn deployment trên IVP")} showSearch optionFilterProp="label"
            options={deployments.data?.map((item) => ({
              value: item.id,
              label:
               `${item.deployment_name} · ${item.status}`,
            }))} onChange={select} /></label>
          {deployment && <div className="infer-model-meta"><Tag color={ready ? "success" :
            deployment.status === "FAILED" ? "error" : "default"}>{deployment.status}</Tag>
          <span>{deployment.model_repository ?? translate("IVP chưa cung cấp thông tin model")}</span>
          {deployment.model_revision && <code>{`${translate("rev")} `}{deployment.model_revision}</code>}
          {deployment.status === "STOPPED" && <Button icon={<PlayCircleOutlined />} data-testid=
            "infer-start-deployment"
          loading={start.isPending} disabled={controlsDisabled} onClick={() => {
            stop.reset();
            start.mutate(selected);
          }}>{translate("Bật deployment")}</Button>}
          {["RUNNING", "PROCESSING", "RESTARTING"].includes(deployment.status) && <Button icon={
            <PoweroffOutlined />} data-testid="infer-stop-deployment"
          loading={stop.isPending} disabled={controlsDisabled || deployment.status !== "RUNNING"} title=
            {translate("Dừng phục vụ infer, giữ model và cấu hình triển khai")}
          onClick={() => { start.reset(); stop.mutate(selected); }}>{translate("Tắt deployment")}</Button>}
          {["FAILED", "STOPPED"].includes(deployment.status) && <Button danger icon={<DeleteOutlined />}
            data-testid="infer-delete-deployment"
            loading={deleting} disabled={controlsDisabled} onClick={() => { void removeDeployment(); }}>
            {deployment.status === "FAILED" ? translate("Xóa deployment lỗi") : translate("Xóa deployment")}</Button>}</div>}
          {deleteError && <Alert type="error" showIcon data-testid="infer-delete-error" message={deleteError} />}
          {(start.error || stop.error) && <Alert type="error" showIcon data-testid="infer-control-error" message={
            (start.error ?? stop.error)!.message} />}
          {deployment && !ready && <Alert type="info" data-testid="infer-deployment-not-ready"
            message={deployment.status === "STOPPED" ?
              translate("Deployment đang tắt. Bật deployment để tiếp tục sử dụng model.") :
              translate("Chờ deployment RUNNING và tương thích OpenAI để thử model.")} />}
          {!deployments.isPending && !deployments.error && !deployments.data?.length &&
             <p>{translate("Chưa có deployment")}</p>}
        </>}
      </section>
      <InferPlayground fields={taskFields} parameters={parameters} task={task} run={runInfer} onBusyChange={setBusy}
        summary={`${TASK_LABELS[task]} · ${maxTokens} token · ${temperature} temperature`}
        ready={!!ready && !controlling && !!prompt.trim()}
        notReadyHint={!ready ? (mode === "ivp" ? translate("Chọn deployment RUNNING để chạy infer.") :
          translate("Chọn preset hoặc nhập URL và model của endpoint.")) : translate("Nhập prompt để chạy.")} />
      <details className="infer-resource-panel" data-testid="infer-resources-panel">
        <summary data-testid="infer-resources-toggle"><DatabaseOutlined aria-hidden=
          "true" /><span><strong>{translate("Tài nguyên triển khai")}</strong>
          <small>{translate("Xem cụm, GPU nguyên card và các phần MIG còn trống.")}</small></span>
        {clusters.data && <span className="infer-heading-meta">{clusters.data.filter((item) => item.is_active).length}{` ${translate("cụm hoạt động")}`}</span>}
        </summary>
        <div className="infer-resource-content">
          <p className="training-hint">{translate("Số liệu tổng theo loại GPU/profile; IVP tự chọn card vật lý khi triển khai.")}{clusters.data && <>{` ${translate("Cập nhật:")} `}{
            new Date(clusters.dataUpdatedAt).toLocaleTimeString(intlLocale)}{translate(". Bấm Làm mới để cập nhật.")}</>}</p>
          {clusters.isPending && <p role="status">{translate("Đang đọc tài nguyên IVP…")}</p>}
          {clusters.data && <IvpResources clusters={clusters.data} />}
        </div>
      </details>
      {clusters.error && <Alert type="error" data-testid="ivp-resources-error" message={clusters.error.message} />}
    </> : <InferReview keyTyped={!presetName && !!apiKey} task={task} prompt={prompt} maxTokens={maxTokens}
      endpoint={batchEndpoint}
      config={<div className="infer-form infer-run-config">
        {endpointFields}
        {taskFields}
        {parameters}
      </div>} />}
    <Drawer rootClassName="dataset-hub-page" title={translate("Triển khai model trên IVP")} width="min(640px, 100vw)"
      styles={{ mask: { backgroundColor: "rgba(15, 23, 42, 0.42)", backdropFilter: "blur(1px)" } }}
      open={creating} onClose={() => setCreating(false)} destroyOnClose>
      {creating && <DeployForm repository={repository} revision={revision} onDeployed={(item) => {
        setCreating(false); select(item.id);
      }} />}
    </Drawer>
  </main>;
}
