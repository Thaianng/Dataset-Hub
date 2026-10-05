import { useState } from "react";
import { useHistory, useLocation } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Drawer, Input, InputNumber, Select, Spin, Tag } from "antd";
import { CheckCircleOutlined, DatabaseOutlined, DeleteOutlined, ExperimentOutlined, PlayCircleOutlined, PlusOutlined, PoweroffOutlined,
  ReloadOutlined, SettingOutlined, UploadOutlined } from "@ant-design/icons";
import DatasetTabHeader from "../components/DatasetTabHeader";
import { useCurrentUser } from "../api/useCurrentUser";
import { deleteIvpDeployment, deployIvpModel, getIvpClusters, getIvpDeployments, getIvpModels, getIvpTemplates, getTrainingDefaults, inferIvpModel,
  startIvpDeployment, stopIvpDeployment } from "../api/client";
import type { DeployRequest, InferResult, InferTask, IvpDeployment } from "../api/client";
import InferBoxes, { type InferImage } from "./InferBoxes";
import IvpResources, { clusterGpus, gpuProfileLabel } from "./IvpResources";
import "../components/management-pages.css";
import "./training.css";
import "./infer.css";

function readImage(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => typeof reader.result === "string" ? resolve(reader.result) : reject(new Error("Không đọc được ảnh."));
    reader.onerror = () => reject(new Error(`Không đọc được ${file.name}.`));
    reader.readAsDataURL(file);
  });
}

function DeployForm({ repository, revision, onDeployed }: {
  repository: string; revision: string; onDeployed: (deployment: IvpDeployment) => void;
}) {
  const cache = useQueryClient();
  const models = useQuery({ queryKey: ["mlops", "models"], queryFn: getIvpModels, retry: false });
  const templates = useQuery({ queryKey: ["mlops", "templates"], queryFn: getIvpTemplates, retry: false });
  const clusters = useQuery({ queryKey: ["mlops", "clusters"], queryFn: getIvpClusters, retry: false });
  const [body, setBody] = useState<DeployRequest>({ repository, revision_id: revision, name: "", template_id: "", cluster_id: "",
    cpu_request: 1, cpu_limit: 1, memory_request: 1, memory_limit: 1, gpu_type: null, gpu_profile: "", gpu_limit: null });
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
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }
  return <form className="infer-form infer-deploy-form" data-testid="infer-deploy-form" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
    <p className="training-hint">Chọn phiên bản model và tài nguyên để tạo deployment trên IVP.</p>
    {(models.error || templates.error || clusters.error) && <Alert type="error" showIcon message={models.error?.message ?? templates.error?.message ?? clusters.error?.message} />}
    <h3 className="infer-deploy-heading">1. Phiên bản model</h3>
    <label htmlFor="infer-repository">Model<Select id="infer-repository" data-testid="infer-repository" showSearch
      value={body.repository || undefined} loading={models.isPending} options={models.data?.map((item) => ({ value: item.repository, label: item.repository }))}
      onChange={(value: string) => setBody({ ...body, repository: value, revision_id: "" })} /></label>
    <label htmlFor="infer-revision">Revision<Select id="infer-revision" data-testid="infer-revision" value={body.revision_id || undefined}
      options={revisions.map((item) => ({ value: item.revision_id, label: item.revision_id }))}
      onChange={(value: string) => setBody({ ...body, revision_id: value })} /></label>
    <h3 className="infer-deploy-heading">2. Runtime và cụm triển khai</h3>
    <label htmlFor="infer-deploy-template">Mẫu triển khai IVP<Select id="infer-deploy-template" data-testid="infer-deploy-template" value={body.template_id || undefined}
      options={templates.data?.filter((item) => item.openai_compatible).map((item) => ({ value: item.id, label: item.name }))}
      onChange={(value: string) => {
        const template = templates.data?.find((item) => item.id === value);
        if (template) setBody({ ...body, template_id: value, cpu_request: template.cpu_request, cpu_limit: template.cpu_limit,
          memory_request: template.memory_request, memory_limit: template.memory_limit,
          gpu_type: null, gpu_profile: "", gpu_limit: template.gpu_limit });
      }} /></label>
    <label htmlFor="infer-cluster">Cluster<Select id="infer-cluster" data-testid="infer-cluster" value={body.cluster_id || undefined}
      loading={clusters.isPending} options={clusters.data?.map((item) => ({ value: item.id, label: item.name, disabled: !item.is_active }))}
      onChange={(value: string) => setBody({ ...body, cluster_id: value, gpu_type: null, gpu_profile: "" })} /></label>
    {cluster && <details className="infer-advanced"><summary data-testid="infer-deploy-resources-toggle"><DatabaseOutlined aria-hidden="true" /> Xem tài nguyên cụm</summary>
      <IvpResources clusters={[cluster]} /></details>}
    {body.template_id && <fieldset className="infer-form" disabled={busy}>
      <legend>Tài nguyên mỗi replica · {replicas} replica</legend>
      <div className="infer-parameters">
        {([
          ["cpu_request", "CPU yêu cầu (core)"], ["cpu_limit", "CPU tối đa (core)"],
          ["memory_request", "RAM yêu cầu (GiB)"], ["memory_limit", "RAM tối đa (GiB)"],
        ] as const).map(([key, label]) => <label key={key} htmlFor={`infer-${key}`}>{label}
          <InputNumber id={`infer-${key}`} data-testid={`infer-${key}`} min={0.1} step={0.1} value={body[key]}
            onChange={(value) => { if (value !== null) setBody({ ...body, [key]: value }); }} /></label>)}
      </div>
      <label htmlFor="infer-gpu-type">Loại GPU<Select id="infer-gpu-type" data-testid="infer-gpu-type" value={body.gpu_type ?? undefined}
        disabled={!cluster || !needsGpu} placeholder="Chọn GPU của cụm"
        options={gpuTypes.map((type) => ({ value: type, label: type }))}
        onChange={(value: string) => setBody({ ...body, gpu_type: value, gpu_profile: "" })} /></label>
      <label htmlFor="infer-gpu-profile">GPU profile<Select id="infer-gpu-profile" data-testid="infer-gpu-profile" value={body.gpu_profile || undefined}
        disabled={!body.gpu_type || !needsGpu} placeholder="Chọn nguyên card hoặc phần MIG còn trống"
        options={gpuResources.filter((item) => item.type === body.gpu_type).map((item) => ({ value: item.profile,
          label: `${gpuProfileLabel(item.profile)} · ${item.free === null ? "chưa có số liệu" : `${item.free}/${item.total} trống`}`,
          disabled: item.free === null || item.free === 0 }))}
        onChange={(value: string) => setBody({ ...body, gpu_profile: value })} /></label>
      <label htmlFor="infer-gpu-limit">Số GPU<InputNumber id="infer-gpu-limit" data-testid="infer-gpu-limit" min={0} precision={0}
        value={body.gpu_limit} onChange={(value) => {
          if (value !== null) setBody({ ...body, gpu_limit: value, gpu_type: value === 0 ? null : body.gpu_type,
            gpu_profile: value === 0 ? "nvidia.com/gpu" : needsGpu ? body.gpu_profile : "" });
        }} /></label>
      {(body.cpu_request > body.cpu_limit || body.memory_request > body.memory_limit) &&
        <Alert type="error" message="Tài nguyên yêu cầu không được lớn hơn giới hạn tối đa." />}
      {needsGpu && cluster && gpuUnavailable && <Alert type="warning" data-testid="infer-gpu-warning"
        message={gpu && gpu.free !== null ? `Cần ${body.gpu_limit! * (replicas ?? 0)} GPU cho ${replicas} replica; profile chỉ còn ${gpu.free} trống.` : "Chọn loại GPU và profile còn trống của cụm."} />}
    </fieldset>}
    <h3 className="infer-deploy-heading">3. Tạo deployment</h3>
    <label htmlFor="infer-deploy-name">Tên deployment<Input id="infer-deploy-name" data-testid="infer-deploy-name" value={body.name}
      placeholder="hoa-don-v2" maxLength={120} onChange={(event) => setBody({ ...body, name: event.target.value })} /></label>
    {error && <Alert type="error" showIcon message={error} />}
    <Button type="primary" htmlType="submit" data-testid="infer-deploy-submit" loading={busy}
      disabled={!body.repository || !body.revision_id || !body.template_id || !body.cluster_id || gpuUnavailable || body.cpu_request > body.cpu_limit || body.memory_request > body.memory_limit || !/^[a-z0-9][a-z0-9-]*$/.test(body.name)}>Triển khai</Button>
  </form>;
}

export default function InferPage() {
  const user = useCurrentUser();
  const history = useHistory();
  const params = new URLSearchParams(useLocation().search);
  const selected = params.get("deployment") ?? "";
  const repository = params.get("repository") ?? "";
  const revision = params.get("revision") ?? "";
  const cache = useQueryClient();
  const deployments = useQuery({ queryKey: ["mlops", "deployments"], queryFn: getIvpDeployments,
    enabled: !!user?.is_admin, retry: false, refetchInterval: 10000 });
  const clusters = useQuery({ queryKey: ["mlops", "clusters"], queryFn: getIvpClusters,
    enabled: !!user?.is_admin, retry: false, refetchOnWindowFocus: false });
  const [creating, setCreating] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [task, setTask] = useState<InferTask>("question-answering");
  const defaults = useQuery({ queryKey: ["training", "defaults"], queryFn: getTrainingDefaults, enabled: !!user?.is_admin, staleTime: Infinity });
  const [image, setImage] = useState<InferImage | null>(null);
  const [maxTokens, setMaxTokens] = useState(512);
  const [temperature, setTemperature] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<InferResult | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const start = useMutation({ mutationFn: startIvpDeployment, onSuccess: deploymentUpdated });
  const stop = useMutation({ mutationFn: stopIvpDeployment, onSuccess: deploymentUpdated });
  const controlling = start.isPending || stop.isPending;
  const controlsDisabled = busy || deleting || controlling || !!deployments.error;
  const deployment = deployments.data?.find((item) => item.id === selected);
  const ready = deployment?.status === "RUNNING" && deployment.openai_compatible;
  async function deploymentUpdated(updated: IvpDeployment): Promise<void> {
    setResult(null); setError("");
    cache.setQueryData<IvpDeployment[]>(["mlops", "deployments"], (items) => items?.map((item) => item.id === updated.id ? updated : item));
    await Promise.all([
      cache.invalidateQueries({ queryKey: ["mlops", "deployments"] }),
      cache.invalidateQueries({ queryKey: ["mlops", "clusters"] }),
    ]);
  }
  function select(id: string): void {
    setResult(null); setError(""); setDeleteError("");
    start.reset(); stop.reset();
    history.replace(id ? `/infer?deployment=${encodeURIComponent(id)}` : "/infer");
  }
  async function removeDeployment(): Promise<void> {
    setDeleting(true); setDeleteError("");
    try {
      await deleteIvpDeployment(selected);
      cache.setQueryData<IvpDeployment[]>(["mlops", "deployments"], (items) => items?.filter((item) => item.id !== selected));
      select("");
      await cache.invalidateQueries({ queryKey: ["mlops"] });
    } catch (reason) { setDeleteError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setDeleting(false); }
  }
  async function imageSelected(file: File): Promise<void> {
    setError(""); setImage(null); setResult(null);
    if (file.size > 10 * 1024 * 1024 || !["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
      setError("Chọn ảnh PNG, JPEG hoặc WebP tối đa 10 MB."); return;
    }
    try {
      const url = await readImage(file);
      const decoded = new Image(); decoded.src = url; await decoded.decode();
      setImage({ url, width: decoded.naturalWidth, height: decoded.naturalHeight, original_name: file.name });
    }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }
  async function infer(): Promise<void> {
    setBusy(true); setError(""); setResult(null);
    try {
      setResult(await inferIvpModel(selected, { task, prompt, image: image?.url ?? null, max_tokens: maxTokens, temperature }));
      await cache.invalidateQueries({ queryKey: ["mlops", "publications"] });
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }
  if (!user) return <p role="status">Đang tải tài khoản…</p>;
  if (!user.is_admin) return <Alert type="info" message="Infer hiện dành cho Admin Hub sử dụng kết nối IVP chung." />;
  return <main className="hub-management-page training-page infer-page" data-testid="infer-page">
    <DatasetTabHeader title="Infer" description="Thử nghiệm model với prompt và ảnh, xem kết quả ngay trong workspace."
      actions={<><Button icon={<ReloadOutlined />} data-testid="infer-refresh" onClick={() => void cache.invalidateQueries({ queryKey: ["mlops"] })}>Làm mới</Button>
        <Button icon={<PlusOutlined />} data-testid="infer-create" disabled={controlsDisabled || deployments.isPending} onClick={() => setCreating(true)}>Triển khai model</Button></>} />
    {deployments.error && <Alert data-testid="infer-connection-error" type="error" showIcon message="Không đọc được deployment từ IVP"
      description={deployments.error.message} />}
    {repository && !selected && <Alert type="info" message={`${repository} · revision ${revision}`}
      description="Bấm Triển khai model hoặc chọn deployment đang chạy đúng revision này để test." />}
    <section className="training-card infer-model-card" aria-labelledby="infer-model-heading">
      <div className="infer-panel-heading"><span className="infer-panel-icon"><DatabaseOutlined aria-hidden="true" /></span>
        <div><h3 id="infer-model-heading">Model triển khai</h3><p>Chọn deployment để bắt đầu thử nghiệm.</p></div>
        {deployments.data && <span className="infer-heading-meta">{deployments.data.filter((item) => item.status === "RUNNING" && item.openai_compatible).length} sẵn sàng</span>}
      </div>
      <label className="infer-model-select" htmlFor="infer-deployment">Deployment<Select id="infer-deployment" data-testid="infer-deployment"
        value={selected || undefined} loading={deployments.isPending} disabled={controlsDisabled} placeholder="Chọn deployment trên IVP" showSearch optionFilterProp="label"
        options={deployments.data?.map((item) => ({ value: item.id, label: `${item.deployment_name} · ${item.status}` }))} onChange={select} /></label>
      {deployment && <div className="infer-model-meta"><Tag color={ready ? "success" : deployment.status === "FAILED" ? "error" : "default"}>{deployment.status}</Tag>
        <span>{deployment.model_repository ?? "IVP chưa cung cấp thông tin model"}</span>
        {deployment.model_revision && <code>rev {deployment.model_revision}</code>}
        {deployment.status === "STOPPED" && <Button icon={<PlayCircleOutlined />} data-testid="infer-start-deployment"
          loading={start.isPending} disabled={controlsDisabled} onClick={() => { stop.reset(); start.mutate(selected); }}>Bật deployment</Button>}
        {["RUNNING", "PROCESSING", "RESTARTING"].includes(deployment.status) && <Button icon={<PoweroffOutlined />} data-testid="infer-stop-deployment"
          loading={stop.isPending} disabled={controlsDisabled || deployment.status !== "RUNNING"} title="Dừng phục vụ infer, giữ model và cấu hình triển khai"
          onClick={() => { start.reset(); stop.mutate(selected); }}>Tắt deployment</Button>}
        {["FAILED", "STOPPED"].includes(deployment.status) && <Button danger icon={<DeleteOutlined />} data-testid="infer-delete-deployment"
          loading={deleting} disabled={controlsDisabled} onClick={() => void removeDeployment()}>
          {deployment.status === "FAILED" ? "Xóa deployment lỗi" : "Xóa deployment"}</Button>}</div>}
      {deleteError && <Alert type="error" showIcon data-testid="infer-delete-error" message={deleteError} />}
      {(start.error || stop.error) && <Alert type="error" showIcon data-testid="infer-control-error" message={(start.error ?? stop.error)!.message} />}
      {deployment && !ready && <Alert type="info" data-testid="infer-deployment-not-ready"
        message={deployment.status === "STOPPED" ? "Deployment đang tắt. Bật deployment để tiếp tục sử dụng model." : "Chờ deployment RUNNING và tương thích OpenAI để thử model."} />}
      {!deployments.isPending && !deployments.error && !deployments.data?.length && <p>Chưa có deployment. Bấm Triển khai model để tạo từ mẫu runtime và cluster trên IVP.</p>}
    </section>
    <div className="infer-columns">
      <form className="training-card infer-form infer-input-card" data-testid="infer-input" onSubmit={(event) => { event.preventDefault(); void infer(); }}>
        <div className="infer-panel-heading"><span className="infer-panel-icon"><ExperimentOutlined aria-hidden="true" /></span>
          <div><h3>Đầu vào</h3><p>Chọn bài toán và dữ liệu cần thử.</p></div></div>
        <label htmlFor="infer-task">Bài toán<select id="infer-task" data-testid="infer-task" value={task} disabled={busy || defaults.isPending || !!defaults.error}
          onChange={(event) => {
            const next = event.target.value as InferTask; setTask(next); setResult(null); setError("");
            const prompts = { "question-answering": "", "document-layout": defaults.data!.layout_prompt,
              "object-detection": defaults.data!.detection_prompt, "text-detection": defaults.data!.text_detection_prompt };
            setPrompt(prompts[next]);
          }}>
          <option value="question-answering">Hỏi đáp · Text / VQA</option>
          <option value="object-detection">Object Detection · Box</option>
          <option value="text-detection">Text Detection · Box</option>
          <option value="document-layout">Document Layout · Box</option>
        </select></label>
        {defaults.error && <Alert type="error" message={defaults.error.message} />}
        {task !== "question-answering" && <details className="infer-response-schema"><summary>Định dạng kết quả box</summary>
          <p className="training-hint">Model trả về JSON [{'{'}"label":"Paragraph","bbox_2d":[x1,y1,x2,y2]{'}'}], tọa độ chuẩn hoá 0–1000.</p></details>}
        <label htmlFor="infer-prompt">Prompt<Input.TextArea id="infer-prompt" data-testid="infer-prompt" rows={5} maxLength={16000}
          value={prompt} disabled={busy} onChange={(event) => setPrompt(event.target.value)} placeholder="Ví dụ: Trích xuất các trường thông tin trong ảnh hoá đơn." /></label>
        <div className="infer-image-field"><span>Ảnh đầu vào <span className="infer-field-optional">{task === "question-answering" ? "Tuỳ chọn" : "Bắt buộc"}</span></span>
          <label className="infer-upload" htmlFor="infer-image"><UploadOutlined aria-hidden="true" />
            <span><strong>{image ? image.original_name : "Chọn ảnh để thử model"}</strong><small>PNG, JPEG, WebP · tối đa 10 MB</small></span>
            <input id="infer-image" data-testid="infer-image" type="file" accept="image/png,image/jpeg,image/webp"
              aria-required={task !== "question-answering"} disabled={busy}
              onChange={(event) => { const file = event.target.files?.[0]; if (file) void imageSelected(file); else { setImage(null); setResult(null); } }} />
          </label></div>
        {image && <img className="infer-preview" src={image.url} alt="Ảnh đầu vào để thử model" />}
        <details className="infer-advanced"><summary data-testid="infer-parameters-toggle"><SettingOutlined aria-hidden="true" /> Tham số sinh
          <span>{maxTokens} token · {temperature} temperature</span></summary><div className="infer-parameters">
          <label htmlFor="infer-max-tokens">Token tối đa<InputNumber id="infer-max-tokens" min={1} max={4096} value={maxTokens} disabled={busy}
            onChange={(value) => { if (value !== null) setMaxTokens(value); }} /></label>
          <label htmlFor="infer-temperature">Temperature<InputNumber id="infer-temperature" min={0} max={2} step={0.1} value={temperature} disabled={busy}
            onChange={(value) => { if (value !== null) setTemperature(value); }} /></label>
        </div></details>
        {error && <Alert data-testid="infer-input-error" type="error" showIcon message={error} />}
        <div className="infer-submit-area">
          {!ready && <p className="training-hint">Chọn deployment RUNNING để chạy infer.</p>}
          {ready && task !== "question-answering" && !image && <p className="training-hint">Thêm ảnh đầu vào để thử bài toán box.</p>}
          <Button type="primary" icon={<PlayCircleOutlined />} htmlType="submit" data-testid="infer-submit" loading={busy}
            disabled={!ready || controlling || !prompt.trim() || (task !== "question-answering" && !image)}>Chạy infer</Button>
        </div>
      </form>
      <section className="training-card infer-result" aria-live="polite" aria-busy={busy} data-testid="infer-result">
        <div className="infer-panel-heading"><span className="infer-panel-icon"><CheckCircleOutlined aria-hidden="true" /></span>
          <div><h3>Kết quả</h3><p>Phản hồi trực tiếp từ model.</p></div>
          {result && !busy && <Tag color="success">{result.elapsed_ms.toLocaleString("vi-VN")} ms</Tag>}
        </div>
        {busy ? <div className="infer-result-empty" role="status"><Spin size="large" /><strong>Đang chạy infer</strong><p>Đang chờ phản hồi từ model trên IVP…</p></div> : result ? <>
          <div className="infer-result-content">{task !== "question-answering" && image ? <InferBoxes key={result.text} image={image} regions={result.regions} /> : <pre>{result.text}</pre>}</div>
          {task !== "question-answering" && <details className="infer-advanced"><summary>JSON kết quả</summary><pre>{result.text}</pre></details>}
          <p className="infer-result-footer"><CheckCircleOutlined aria-hidden="true" /> Infer thành công. Với revision từ Training, bạn có thể quay lại để giải phóng checkpoint.</p>
        </> : <div className="infer-result-empty"><span className="infer-empty-icon"><ExperimentOutlined aria-hidden="true" /></span>
          <strong>Sẵn sàng cho lần thử đầu tiên</strong><p>Chọn model, nhập prompt và bấm Chạy infer.<br />Câu trả lời hoặc các vùng nhận diện sẽ xuất hiện ở đây.</p></div>}
      </section>
    </div>
    <details className="infer-resource-panel" data-testid="infer-resources-panel">
      <summary data-testid="infer-resources-toggle"><DatabaseOutlined aria-hidden="true" /><span><strong>Tài nguyên triển khai</strong>
        <small>Xem cụm, GPU nguyên card và các phần MIG còn trống.</small></span>
        {clusters.data && <span className="infer-heading-meta">{clusters.data.filter((item) => item.is_active).length} cụm hoạt động</span>}
      </summary>
      <div className="infer-resource-content">
        <p className="training-hint">Số liệu tổng theo loại GPU/profile; IVP tự chọn card vật lý khi triển khai.
          {clusters.data && <> Cập nhật: {new Date(clusters.dataUpdatedAt).toLocaleTimeString("vi-VN")}. Bấm Làm mới để cập nhật.</>}</p>
        {clusters.isPending && <p role="status">Đang đọc tài nguyên IVP…</p>}
        {clusters.data && <IvpResources clusters={clusters.data} />}
      </div>
    </details>
    {clusters.error && <Alert type="error" data-testid="ivp-resources-error" message={clusters.error.message} />}
    <Drawer rootClassName="dataset-hub-page" title="Triển khai model trên IVP" width="min(640px, 100vw)"
      styles={{ mask: { backgroundColor: "rgba(15, 23, 42, 0.42)", backdropFilter: "blur(1px)" } }}
      open={creating} onClose={() => setCreating(false)} destroyOnClose>
      {creating && <DeployForm repository={repository} revision={revision} onDeployed={(item) => { setCreating(false); select(item.id); }} />}
    </Drawer>
  </main>;
}
