import { useState } from "react";
import { useHistory, useLocation } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Drawer, Input, InputNumber, Select, Tag } from "antd";
import { PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import DatasetTabHeader from "../components/DatasetTabHeader";
import { useCurrentUser } from "../api/useCurrentUser";
import { deployIvpModel, getIvpClusters, getIvpDeployments, getIvpModels, getIvpTemplates, getTrainingDefaults, inferIvpModel } from "../api/client";
import type { DeployRequest, InferResult, InferTask, IvpDeployment } from "../api/client";
import InferBoxes, { type InferImage } from "./InferBoxes";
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
  async function submit(): Promise<void> {
    setBusy(true); setError("");
    try {
      const result = await deployIvpModel(body);
      await cache.invalidateQueries({ queryKey: ["mlops"] });
      onDeployed(result);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }
  return <form className="infer-form" data-testid="infer-deploy-form" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
    <p>Chọn revision, mẫu runtime và cluster. Kiểm tra tài nguyên của mẫu để phù hợp với cluster trước khi triển khai.</p>
    {(models.error || templates.error || clusters.error) && <Alert type="error" showIcon message={models.error?.message ?? templates.error?.message ?? clusters.error?.message} />}
    <label htmlFor="infer-repository">Model<Select id="infer-repository" data-testid="infer-repository" showSearch
      value={body.repository || undefined} loading={models.isPending} options={models.data?.map((item) => ({ value: item.repository, label: item.repository }))}
      onChange={(value: string) => setBody({ ...body, repository: value, revision_id: "" })} /></label>
    <label htmlFor="infer-revision">Revision<Select id="infer-revision" data-testid="infer-revision" value={body.revision_id || undefined}
      options={revisions.map((item) => ({ value: item.revision_id, label: item.revision_id }))}
      onChange={(value: string) => setBody({ ...body, revision_id: value })} /></label>
    <label htmlFor="infer-deploy-template">Mẫu triển khai IVP<Select id="infer-deploy-template" data-testid="infer-deploy-template" value={body.template_id || undefined}
      options={templates.data?.filter((item) => item.openai_compatible).map((item) => ({ value: item.id, label: item.name }))}
      onChange={(value: string) => {
        const template = templates.data?.find((item) => item.id === value);
        if (template) setBody({ ...body, template_id: value, cpu_request: template.cpu_request, cpu_limit: template.cpu_limit,
          memory_request: template.memory_request, memory_limit: template.memory_limit,
          gpu_type: template.gpu_type, gpu_profile: template.gpu_profile, gpu_limit: template.gpu_limit });
      }} /></label>
    <label htmlFor="infer-cluster">Cluster<Select id="infer-cluster" data-testid="infer-cluster" value={body.cluster_id || undefined}
      loading={clusters.isPending} options={clusters.data?.map((item) => ({ value: item.id, label: item.name, disabled: !item.is_active }))}
      onChange={(value: string) => setBody({ ...body, cluster_id: value })} /></label>
    {body.template_id && <fieldset className="infer-form" disabled={busy}>
      <legend>Tài nguyên mỗi replica</legend>
      <div className="infer-parameters">
        {([
          ["cpu_request", "CPU yêu cầu (core)"], ["cpu_limit", "CPU tối đa (core)"],
          ["memory_request", "RAM yêu cầu (GiB)"], ["memory_limit", "RAM tối đa (GiB)"],
        ] as const).map(([key, label]) => <label key={key} htmlFor={`infer-${key}`}>{label}
          <InputNumber id={`infer-${key}`} data-testid={`infer-${key}`} min={0.1} step={0.1} value={body[key]}
            onChange={(value) => { if (value !== null) setBody({ ...body, [key]: value }); }} /></label>)}
      </div>
      <label htmlFor="infer-gpu-type">Loại GPU<Input id="infer-gpu-type" data-testid="infer-gpu-type" value={body.gpu_type ?? ""}
        placeholder="Ví dụ: NVIDIA_H200" onChange={(event) => setBody({ ...body, gpu_type: event.target.value || null })} /></label>
      <label htmlFor="infer-gpu-profile">GPU profile<Input id="infer-gpu-profile" data-testid="infer-gpu-profile" value={body.gpu_profile}
        onChange={(event) => setBody({ ...body, gpu_profile: event.target.value })} /></label>
      <label htmlFor="infer-gpu-limit">Số GPU<InputNumber id="infer-gpu-limit" data-testid="infer-gpu-limit" min={0} precision={0}
        value={body.gpu_limit} onChange={(value) => setBody({ ...body, gpu_limit: value })} /></label>
      {(body.cpu_request > body.cpu_limit || body.memory_request > body.memory_limit) &&
        <Alert type="error" message="Tài nguyên yêu cầu không được lớn hơn giới hạn tối đa." />}
    </fieldset>}
    <label htmlFor="infer-deploy-name">Tên deployment<Input id="infer-deploy-name" data-testid="infer-deploy-name" value={body.name}
      placeholder="hoa-don-v2" maxLength={120} onChange={(event) => setBody({ ...body, name: event.target.value })} /></label>
    {error && <Alert type="error" showIcon message={error} />}
    <Button type="primary" htmlType="submit" data-testid="infer-deploy-submit" loading={busy}
      disabled={!body.repository || !body.revision_id || !body.template_id || !body.cluster_id || !body.gpu_profile || body.cpu_request > body.cpu_limit || body.memory_request > body.memory_limit || !/^[a-z0-9][a-z0-9-]*$/.test(body.name)}>Triển khai</Button>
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
  const deployment = deployments.data?.find((item) => item.id === selected);
  const ready = deployment?.status === "RUNNING" && deployment.openai_compatible;
  function select(id: string): void {
    setResult(null); setError("");
    history.replace(`/infer?deployment=${encodeURIComponent(id)}`);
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
  return <main className="hub-management-page training-page" data-testid="infer-page">
    <DatasetTabHeader title="Infer" description="Triển khai phiên bản model trên IVP và thử bằng prompt hoặc ảnh."
      actions={<><Button icon={<ReloadOutlined />} data-testid="infer-refresh" onClick={() => void deployments.refetch()}>Làm mới</Button>
        <Button icon={<PlusOutlined />} data-testid="infer-create" disabled={busy || deployments.isPending || !!deployments.error} onClick={() => setCreating(true)}>Triển khai model</Button></>} />
    {deployments.error && <Alert data-testid="infer-connection-error" type="error" showIcon message="Không đọc được deployment từ IVP"
      description={deployments.error.message} />}
    {repository && !selected && <Alert type="info" message={`${repository} · revision ${revision}`}
      description="Bấm Triển khai model hoặc chọn deployment đang chạy đúng revision này để test." />}
    <section className="training-card">
      <label className="training-yaml" htmlFor="infer-deployment">Deployment<Select id="infer-deployment" data-testid="infer-deployment"
        value={selected || undefined} loading={deployments.isPending} disabled={busy} placeholder="Chọn deployment trên IVP" showSearch optionFilterProp="label"
        options={deployments.data?.map((item) => ({ value: item.id, label: `${item.deployment_name} · ${item.status}` }))} onChange={select} /></label>
      {deployment && <div className="training-list-actions"><Tag>{deployment.status}</Tag><span>{deployment.model_repository} · {deployment.model_revision}</span></div>}
      {deployment && !ready && <Alert type="info" message="Chờ deployment RUNNING và tương thích OpenAI để thử model." />}
      {!deployments.isPending && !deployments.error && !deployments.data?.length && <p>Chưa có deployment. Bấm Triển khai model để tạo từ mẫu runtime và cluster trên IVP.</p>}
    </section>
    <div className="infer-columns">
      <form className="training-card infer-form" onSubmit={(event) => { event.preventDefault(); void infer(); }}>
        <h3>Đầu vào</h3>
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
        {task !== "question-answering" && <p className="training-hint">Cần ảnh. Model trả về JSON [{'{'}"label":"Paragraph","bbox_2d":[x1,y1,x2,y2]{'}'}], tọa độ chuẩn hoá 0–1000.</p>}
        <label htmlFor="infer-prompt">Prompt<Input.TextArea id="infer-prompt" data-testid="infer-prompt" rows={7} maxLength={16000}
          value={prompt} disabled={busy} onChange={(event) => setPrompt(event.target.value)} placeholder="Ví dụ: Trích xuất các trường thông tin trong ảnh hoá đơn." /></label>
        <label htmlFor="infer-image">Ảnh đính kèm (tuỳ chọn)<input id="infer-image" data-testid="infer-image" type="file" accept="image/png,image/jpeg,image/webp"
          disabled={busy} onChange={(event) => { const file = event.target.files?.[0]; if (file) void imageSelected(file); else { setImage(null); setResult(null); } }} /></label>
        {image && <img className="infer-preview" src={image.url} alt="Ảnh đầu vào để thử model" />}
        <div className="infer-parameters">
          <label htmlFor="infer-max-tokens">Token tối đa<InputNumber id="infer-max-tokens" min={1} max={4096} value={maxTokens} disabled={busy}
            onChange={(value) => { if (value !== null) setMaxTokens(value); }} /></label>
          <label htmlFor="infer-temperature">Temperature<InputNumber id="infer-temperature" min={0} max={2} step={0.1} value={temperature} disabled={busy}
            onChange={(value) => { if (value !== null) setTemperature(value); }} /></label>
        </div>
        {error && <Alert data-testid="infer-input-error" type="error" showIcon message={error} />}
        <Button type="primary" htmlType="submit" data-testid="infer-submit" loading={busy} disabled={!ready || !prompt.trim() || (task !== "question-answering" && !image)}>Chạy infer</Button>
      </form>
      <section className="training-card infer-result" aria-live="polite" aria-busy={busy} data-testid="infer-result">
        <h3>Kết quả</h3>
        {busy ? <p role="status">Đang chờ model trả lời…</p> : result ? <>
          <Tag color="success">Infer thành công · {result.elapsed_ms.toLocaleString("vi-VN")} ms</Tag>
          {task !== "question-answering" && image ? <InferBoxes key={result.text} image={image} regions={result.regions} /> : <pre>{result.text}</pre>}
          {task !== "question-answering" && <details><summary>JSON kết quả</summary><pre>{result.text}</pre></details>}
          <p className="training-hint">Nếu đây là revision từ Training, bạn có thể quay lại lượt training để giải phóng checkpoint.</p>
        </> : <p className="training-hint">Chọn deployment, nhập prompt rồi chạy infer để xem kết quả.</p>}
      </section>
    </div>
    <Drawer rootClassName="dataset-hub-page" title="Triển khai model trên IVP" width="min(640px, 100vw)"
      styles={{ mask: { backgroundColor: "rgba(15, 23, 42, 0.42)", backdropFilter: "blur(1px)" } }}
      open={creating} onClose={() => setCreating(false)} destroyOnClose>
      {creating && <DeployForm repository={repository} revision={revision} onDeployed={(item) => { setCreating(false); select(item.id); }} />}
    </Drawer>
  </main>;
}
