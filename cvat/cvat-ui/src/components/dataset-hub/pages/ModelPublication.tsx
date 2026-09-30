import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Popconfirm, Tag } from "antd";
import { getModelPublications, publishTrainingRun, releaseTrainingCheckpoint } from "../api/client";
import type { ModelPublication as Publication, RunMetrics } from "../api/client";

export const PUBLICATION_LABELS: Record<Publication["state"], string> = {
  waiting_training: "Chờ training", exporting: "Đang đóng gói model", uploading: "Đang upload",
  uploaded: "Đã lưu trên IVP · chờ test", ready: "Đã infer thành công", released: "Đã giải phóng checkpoint", failed: "Upload lỗi",
};

export default function ModelPublication({ metrics }: { metrics: RunMetrics }) {
  const cache = useQueryClient();
  const publications = useQuery({ queryKey: ["mlops", "publications"], queryFn: getModelPublications, refetchInterval: 10000 });
  const item = publications.data?.find((entry) => entry.run_name === metrics.name);
  const [repository, setRepository] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function publish(): Promise<void> {
    setBusy(true); setError("");
    try { await publishTrainingRun(metrics.name, item?.repository ?? repository); await cache.invalidateQueries({ queryKey: ["mlops"] }); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }
  async function release(): Promise<void> {
    setBusy(true); setError("");
    try { await releaseTrainingCheckpoint(metrics.name); await cache.invalidateQueries({ queryKey: ["mlops"] }); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }
  return <section className="training-card" data-testid="model-publication">
    <h3>Model trên IVP</h3>
    {publications.error && <Alert type="error" message={publications.error.message} />}
    {item ? <>
      <div className="training-list-actions"><Tag data-testid="publication-state" color={item.state === "failed" ? "error" : item.state === "ready" ? "success" : "processing"}>
        {PUBLICATION_LABELS[item.state]}</Tag><strong>{item.repository}</strong>
        {item.revision_id && <code>{item.revision_id}</code>}</div>
      {item.error && <Alert type="error" showIcon message={item.error} />}
      <div className="training-list-actions">
        {item.revision_id && <Link data-testid="publication-infer" to={`/infer?repository=${encodeURIComponent(item.repository)}&revision=${encodeURIComponent(item.revision_id)}${item.deployment_id ? `&deployment=${encodeURIComponent(item.deployment_id)}` : ""}`}>Triển khai & thử model</Link>}
        {item.state === "failed" && <Button data-testid="publication-retry" loading={busy} onClick={() => void publish()}>Thử upload lại</Button>}
        {item.state === "ready" && <Popconfirm title="Giải phóng checkpoint trên server training?"
          description="Xoá checkpoint đã upload và bản model đã đóng gói. Giữ log, metric, dataset và các checkpoint khác."
          okText="Giải phóng" cancelText="Giữ lại" okButtonProps={{ danger: true, id: "publication-confirm-release" }} onConfirm={release}>
          <Button danger data-testid="publication-release" loading={busy}>Giải phóng checkpoint</Button>
        </Popconfirm>}
      </div>
      {item.checkpoint && <p className="training-hint">Checkpoint: <code>{item.checkpoint}</code></p>}
      {item.state !== "ready" && item.state !== "released" && <p className="training-hint">Chỉ được giải phóng sau khi revision đã upload, triển khai và infer thành công.</p>}
    </> : metrics.phase === "finished" && !metrics.name.includes("--") && !publications.isPending && !publications.error ? <>
      <label className="training-yaml" htmlFor="publication-repository">Repository đích trên IVP
        <Input id="publication-repository" data-testid="publication-repository" value={repository} placeholder="username/model-name"
          onChange={(event) => setRepository(event.target.value)} /></label>
      <Button data-testid="publication-upload" loading={busy} disabled={!/^[\w.-]+\/[\w.-]+$/.test(repository)} onClick={() => void publish()}>Upload model</Button>
    </> : <p className="training-hint">Các lượt training mới tự upload checkpoint tốt nhất sau khi hoàn tất.</p>}
    {error && <Alert type="error" showIcon message={error} />}
  </section>;
}
