import { translate } from "i18n";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Input, Popconfirm, Select, Tag,
} from "antd";
import {
  getIvpConnection, getModelPublications, publishTrainingRun, releaseTrainingCheckpoint,
} from "../api/client";
import type { ModelPublication as Publication, RunMetrics } from "../api/client";

export const PUBLICATION_LABELS: Record<Publication["state"], string> = {
  waiting_training: translate("Chờ training"),
  exporting: translate("Đang đóng gói model"),
  uploading: translate("Đang upload"),
  uploaded: translate("Đã lưu trên IVP · chờ test"),
  ready: translate("Đã infer thành công"),
  released: translate("Đã giải phóng checkpoint"),
  failed: translate("Upload lỗi"),
  removed: translate("Đã gỡ khỏi IVP"),
};

export default function ModelPublication({ metrics }: { metrics: RunMetrics }): JSX.Element {
  const cache = useQueryClient();
  const publications = useQuery({
    queryKey: ["mlops", "publications"],
    queryFn: getModelPublications,
    refetchInterval: 10000,
  });
  const item = publications.data?.find((entry) => entry.run_name === metrics.name);
  const identity = useQuery({
    queryKey: ["mlops", "connection"], queryFn: getIvpConnection, retry: false, staleTime: 60000,
  });
  const [repository, setRepository] = useState<string | null>(null);
  const [checkpoint, setCheckpoint] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const targetRepository = repository ?? item?.repository ?? "";
  const checkpoints = [...new Set([metrics.best_checkpoint, metrics.last_checkpoint].filter((value):
     value is string => !!value))];
  const selectedCheckpoint = checkpoint ?? item?.checkpoint ?? metrics.best_checkpoint ?? metrics.last_checkpoint;
  const canUpload = metrics.phase === "finished" && !metrics.name.includes("--") && !item?.released_at &&
    (!item || item.state === "failed" || item.state === "removed");
  async function publish(): Promise<void> {
    setBusy(true); setError("");
    try {
      await publishTrainingRun(metrics.name, targetRepository, selectedCheckpoint!);
      await cache.invalidateQueries({ queryKey: ["mlops"] });
    } catch (reason) {
      setError(reason instanceof Error ?
        reason.message : String(reason));
    } finally { setBusy(false); }
  }
  async function release(): Promise<void> {
    setBusy(true); setError("");
    try { await releaseTrainingCheckpoint(metrics.name); await cache.invalidateQueries({ queryKey: ["mlops"] }); } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }
  return <section className="training-card" data-testid="model-publication">
    <h3>{translate("Model trên IVP")}</h3>
    {publications.error && <Alert type="error" message={publications.error.message} />}
    {item ? <>
      <div className="training-list-actions"><Tag data-testid="publication-state" color={item.state === "failed" ?
        "error" : item.state === "ready" ? "success" : "processing"}>
        {PUBLICATION_LABELS[item.state]}</Tag><strong>{item.repository}</strong>
      {item.revision_id && <code>{item.revision_id}</code>}</div>
      {item.error && <Alert type="error" showIcon message={item.error} />}
      <div className="training-list-actions">
        {item.revision_id && item.state !== "removed" && <Link data-testid="publication-infer" to={
          `/infer?repository=${encodeURIComponent(item.repository)}&revision=${encodeURIComponent(item.revision_id)}${item.deployment_id ? `&deployment=${encodeURIComponent(item.deployment_id)}` : ""}`}>{translate("Triển khai & thử model")}</Link>}
        {item.state === "ready" && <Popconfirm title={translate("Giải phóng checkpoint trên server training?")}
          description=
            {translate("Xoá checkpoint đã upload và bản model đã đóng gói. Giữ log, metric, dataset và các checkpoint khác.")}
          okText={translate("Giải phóng")} cancelText={translate("Giữ lại")} okButtonProps={{
            danger: true,
            id:
             `publication-confirm-release-${metrics.name}`,
            "data-testid": "publication-confirm-release",
          }}
          onConfirm={release}>
          <Button danger data-testid="publication-release" loading={busy}>{translate("Giải phóng checkpoint")}</Button>
        </Popconfirm>}
      </div>
      {item.checkpoint && <p className="training-hint">{`${translate("Checkpoint:")} `}<code>{item.checkpoint}</code></p>}
      {item.state !== "ready" && item.state !== "released" && item.state !== "removed" && <p className=
        "training-hint">{translate("Upload → Deploy → Infer thành công mới được giải phóng checkpoint.")}</p>}
    </> : null}
    {canUpload && !publications.isPending && !publications.error && <>
      <label htmlFor={`publication-checkpoint-${metrics.name}`}>{translate("Checkpoint")}<Select id={
        `publication-checkpoint-${metrics.name}`} data-testid="publication-checkpoint"
      value={selectedCheckpoint ?? undefined} disabled={busy || !checkpoints.length} placeholder=
        {translate("Không còn checkpoint")}
      options={checkpoints.map((value) => ({
        value,
        label: `${value === metrics.best_checkpoint ? translate("Tốt nhất") : translate("Cuối cùng")} · ${value.split("/").pop()}`,
        "data-testid": `publication-checkpoint-option-${value.split("/").pop()}`,
      }))} onChange={setCheckpoint} /></label>
      <label className="training-yaml" htmlFor={`publication-repository-${metrics.name}`}>{translate("Repository đích trên IVP")}<Input id={`publication-repository-${metrics.name}`} data-testid="publication-repository" value={
        targetRepository} disabled={busy || item?.state === "failed"}
      placeholder={identity.data ? `${identity.data.username}/model-name` : "username/model-name"}
      onChange={(event) => setRepository(event.target.value)} /></label>
      {identity.error && <Alert type="error" message={identity.error.message} />}
      <Button data-testid="publication-upload" loading={busy} disabled={
        !/^[\w.-]+\/[\w.-]+$/.test(targetRepository) || !selectedCheckpoint ||
         !checkpoints.includes(selectedCheckpoint) || !identity.data?.permissions.includes("create:model")}
      onClick={() => { void publish(); }}>{item ? translate("Upload lại") : translate("Upload IVP")}</Button>
    </>}
    {!item && !canUpload && <p className="training-hint">{translate("Chọn model đã train xong để upload.")}</p>}
    {item?.state === "removed" && item.released_at && <p className=
      "training-hint">{translate("Checkpoint đã giải phóng; không còn bản local để upload lại.")}</p>}
    {error && <Alert type="error" showIcon message={error} />}
  </section>;
}
