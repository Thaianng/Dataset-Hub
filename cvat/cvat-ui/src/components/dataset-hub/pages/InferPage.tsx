import { useState } from "react";
import { useHistory, useLocation } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Drawer, Input, InputNumber, Select, Tag } from "antd";
import { PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import DatasetTabHeader from "../components/DatasetTabHeader";
import { useCurrentUser } from "../api/useCurrentUser";
import { deployIvpModel, getIvpDeployments, getIvpModels, getIvpTemplates, inferIvpModel } from "../api/client";
import type { DeployRequest, InferResult, IvpDeployment } from "../api/client";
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

function DeployForm({ deployments, repository, revision, onDeployed }: {
  deployments: IvpDeployment[]; repository: string; revision: string; onDeployed: (deployment: IvpDeployment) => void;
}) {
  const cache = useQueryClient();
  const models = useQuery({ queryKey: ["mlops", "models"], queryFn: getIvpModels, retry: false });
  const templates = useQuery({ queryKey: ["mlops", "templates"], queryFn: getIvpTemplates, retry: false });
  const [body, setBody] = useState<DeployRequest>({ repository, revision_id: revision, name: "", template_id: "", template_deployment_id: "" });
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
    <p>Chọn phiên bản model và cấu hình triển khai đã dùng trên IVP. Deployment mới dùng cùng tài nguyên, runtime và tham số của cấu hình được chọn.</p>
    {(models.error || templates.error) && <Alert type="error" showIcon message={models.error?.message ?? templates.error?.message} />}
    <label htmlFor="infer-repository">Model<Select id="infer-repository" data-testid="infer-repository" showSearch
      value={body.repository || undefined} loading={models.isPending} options={models.data?.map((item) => ({ value: item.repository, label: item.repository }))}
      onChange={(value: string) => setBody({ ...body, repository: value, revision_id: "" })} /></label>
    <label htmlFor="infer-revision">Revision<Select id="infer-revision" data-testid="infer-revision" value={body.revision_id || undefined}
      options={revisions.map((item) => ({ value: item.revision_id, label: item.revision_id }))}
      onChange={(value: string) => setBody({ ...body, revision_id: value })} /></label>
    <label htmlFor="infer-deploy-template">Mẫu triển khai IVP<Select id="infer-deploy-template" data-testid="infer-deploy-template" value={body.template_id || undefined}
      options={templates.data?.map((item) => ({ value: item.id, label: item.name }))}
      onChange={(value: string) => setBody({ ...body, template_id: value })} /></label>
    <label htmlFor="infer-resource-template">Dùng cấu hình tài nguyên từ<Select id="infer-resource-template" data-testid="infer-resource-template" value={body.template_deployment_id || undefined}
      options={deployments.filter((item) => item.openai_compatible).map((item) => ({ value: item.id, label: item.deployment_name }))}
      onChange={(value: string) => setBody({ ...body, template_deployment_id: value })} /></label>
    {!deployments.some((item) => item.openai_compatible) && <Alert type="info" message="Cần có một deployment tương thích OpenAI trên IVP để dùng làm cấu hình tài nguyên." />}
    <label htmlFor="infer-deploy-name">Tên deployment<Input id="infer-deploy-name" data-testid="infer-deploy-name" value={body.name}
      placeholder="hoa-don-v2" maxLength={120} onChange={(event) => setBody({ ...body, name: event.target.value })} /></label>
    {error && <Alert type="error" showIcon message={error} />}
    <Button type="primary" htmlType="submit" data-testid="infer-deploy-submit" loading={busy}
      disabled={!body.repository || !body.revision_id || !body.template_id || !body.template_deployment_id || !/^[a-z0-9][a-z0-9-]*$/.test(body.name)}>Triển khai</Button>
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
  const [image, setImage] = useState<string | null>(null);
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
    try { setImage(await readImage(file)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }
  async function infer(): Promise<void> {
    setBusy(true); setError(""); setResult(null);
    try {
      setResult(await inferIvpModel(selected, { prompt, image, max_tokens: maxTokens, temperature }));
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
      {!deployments.isPending && !deployments.error && !deployments.data?.length && <p>Chưa có deployment. Tạo cấu hình triển khai đầu tiên trên IVP để bắt đầu.</p>}
    </section>
    <div className="infer-columns">
      <form className="training-card infer-form" onSubmit={(event) => { event.preventDefault(); void infer(); }}>
        <h3>Đầu vào</h3>
        <label htmlFor="infer-prompt">Prompt<Input.TextArea id="infer-prompt" data-testid="infer-prompt" rows={7} maxLength={16000}
          value={prompt} disabled={busy} onChange={(event) => setPrompt(event.target.value)} placeholder="Ví dụ: Trích xuất các trường thông tin trong ảnh hoá đơn." /></label>
        <label htmlFor="infer-image">Ảnh đính kèm (tuỳ chọn)<input id="infer-image" data-testid="infer-image" type="file" accept="image/png,image/jpeg,image/webp"
          disabled={busy} onChange={(event) => { const file = event.target.files?.[0]; if (file) void imageSelected(file); else setImage(null); }} /></label>
        {image && <img className="infer-preview" src={image} alt="Ảnh đầu vào để thử model" />}
        <div className="infer-parameters">
          <label htmlFor="infer-max-tokens">Token tối đa<InputNumber id="infer-max-tokens" min={1} max={4096} value={maxTokens} disabled={busy}
            onChange={(value) => { if (value !== null) setMaxTokens(value); }} /></label>
          <label htmlFor="infer-temperature">Temperature<InputNumber id="infer-temperature" min={0} max={2} step={0.1} value={temperature} disabled={busy}
            onChange={(value) => { if (value !== null) setTemperature(value); }} /></label>
        </div>
        {error && <Alert data-testid="infer-input-error" type="error" showIcon message={error} />}
        <Button type="primary" htmlType="submit" data-testid="infer-submit" loading={busy} disabled={!ready || !prompt.trim()}>Chạy infer</Button>
      </form>
      <section className="training-card infer-result" aria-live="polite" aria-busy={busy} data-testid="infer-result">
        <h3>Kết quả</h3>
        {busy ? <p role="status">Đang chờ model trả lời…</p> : result ? <>
          <Tag color="success">Infer thành công · {result.elapsed_ms.toLocaleString("vi-VN")} ms</Tag>
          <pre>{result.text}</pre>
          <p className="training-hint">Nếu đây là revision từ Training, bạn có thể quay lại lượt training để giải phóng checkpoint.</p>
        </> : <p className="training-hint">Chọn deployment, nhập prompt rồi chạy infer để xem kết quả.</p>}
      </section>
    </div>
    <Drawer rootClassName="dataset-hub-page" title="Triển khai model trên IVP" width="min(640px, 100vw)" open={creating} onClose={() => setCreating(false)} destroyOnClose>
      {creating && <DeployForm deployments={deployments.data ?? []} repository={repository} revision={revision} onDeployed={(item) => { setCreating(false); select(item.id); }} />}
    </Drawer>
  </main>;
}
