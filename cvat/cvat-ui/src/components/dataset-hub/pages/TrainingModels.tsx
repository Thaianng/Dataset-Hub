import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Tag } from "antd";
import { evaluateTrainingRun, getModelPublications, getTrainingEvaluations } from "../api/client";
import { PUBLICATION_LABELS } from "./ModelPublication";
import type { EvaluationSuite, TrainingPlan, TrainingRun } from "../api/client";

const SCORE_LABELS: Array<{ key: keyof EvaluationSuite; label: string }> = [
  { key: "exact_match", label: "Exact match ↑" }, { key: "cer", label: "CER ↓" },
  { key: "detection_precision_075", label: "Precision@0.75 ↑" },
  { key: "detection_recall_075", label: "Recall@0.75 ↑" },
  { key: "detection_f1_075", label: "Detection F1@0.75 ↑" },
];

export default function TrainingModels({ runs, plans, onOpen }: {
  runs: TrainingRun[]; plans: TrainingPlan[]; onOpen: (name: string) => void;
}) {
  const cache = useQueryClient();
  const publications = useQuery({ queryKey: ["mlops", "publications"], queryFn: getModelPublications, retry: false,
    refetchInterval: (query) => query.state.data?.some((item) => ["waiting_training", "exporting", "uploading"].includes(item.state)) ? 10000 : false });
  const evaluations = useQuery({ queryKey: ["training", "evaluations"], queryFn: getTrainingEvaluations, retry: false,
    refetchInterval: (query) => runs.some((run) => run.running) || query.state.data?.some((report) => report.state === "running") ? 10000 : false });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  async function evaluate(name: string): Promise<void> {
    setBusy(name); setError("");
    try {
      await evaluateTrainingRun(name);
      await cache.invalidateQueries({ queryKey: ["training", "evaluations"] });
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(null); }
  }
  return <section className="training-models" data-testid="training-models">
    <div className="training-gpu-summary"><div><h3>Phiên bản model & kết quả đánh giá</h3>
      <p className="training-hint">Eval sinh câu trả lời trên tập test riêng của lượt train. ↑ cao là tốt · ↓ thấp là tốt. So sánh trực tiếp khi hai lượt dùng cùng digest tập test.</p></div>
      <Button data-testid="training-eval-refresh" onClick={() => void evaluations.refetch()}>Làm mới eval</Button></div>
    {(error || evaluations.error) && <Alert type="error" message={error || evaluations.error?.message} />}
    {publications.error && <Alert type="error" message={publications.error.message} />}
    {evaluations.isPending && <p role="status">Đang đọc báo cáo eval…</p>}
    {!runs.length && <p>Chưa có model được training.</p>}
    {runs.map((run) => {
      const report = evaluations.data?.find((item) => item.run_name === run.name);
      const publication = publications.data?.find((item) => item.run_name === run.name);
      const plan = plans.find((item) => item.id === run.name.split("--")[0]);
      return <article key={run.name} className="training-card" data-testid={`training-model-${run.name}`}>
        <div className="training-plan-head"><div><h3>{plan?.draft.name ?? run.plan_name ?? run.name}</h3>
          <code>{run.name}</code></div><div className="training-list-actions">
          <Tag color={report?.state === "succeeded" ? "success" : report?.state === "failed" ? "error" : "processing"}>
            {report?.state === "succeeded" ? "Eval hoàn tất" : report?.state === "failed" ? "Eval lỗi" : report?.state === "running" ? "Đang eval" : "Chưa eval"}</Tag>
          <Button data-testid={`training-model-open-${run.name}`} onClick={() => onOpen(run.name)}>Chi tiết training</Button>
          {run.phase === "finished" && report?.state !== "running" && <Button data-testid={`training-eval-${run.name}`}
            disabled={busy !== null} loading={busy === run.name} onClick={() => void evaluate(run.name)}>{report ? "Chạy lại eval" : "Chạy eval"}</Button>}
        </div></div>
        <p>Model: <code>{plan?.draft.base_model || plan?.config.model || "—"}</code></p>
        <p>Checkpoint: <code>{report?.checkpoint ?? "Chưa có báo cáo"}</code></p>
        {publication && <div className="training-list-actions"><Tag>{PUBLICATION_LABELS[publication.state]}</Tag>
          <code>{publication.repository} · {publication.revision_id ?? "Chưa có revision"}</code>
          {publication.revision_id && <Link data-testid={`training-model-infer-${run.name}`}
            to={`/infer?repository=${encodeURIComponent(publication.repository)}&revision=${encodeURIComponent(publication.revision_id)}${publication.deployment_id ? `&deployment=${encodeURIComponent(publication.deployment_id)}` : ""}`}>Triển khai & infer</Link>}
        </div>}
        {report && <div className="training-stats">
          {[{ label: 'Mẫu train', value: report.train_samples }, { label: 'Validation', value: report.val_samples },
            { label: 'Test', value: report.samples }, { label: 'Bước train', value: run.step }].map(({ label, value }) =>
            <div className="training-stat" key={label}><span>{label}</span><strong>{value?.toLocaleString("vi-VN") ?? "—"}</strong></div>)}
        </div>}
        {plan && <details><summary>Nguồn dữ liệu & phân chia</summary>
          {plan.sources.map((source) => <p key={source.dataset_id}><code>{source.dataset_id}</code> · {source.version} · lấy {source.take_percent}% · train/val/test {source.train}/{source.val}/{source.test}%
            <br />Snapshot: <code>{source.members_snapshot_id}</code> · digest <code>{source.content_digest}</code></p>)}
        </details>}
        {report?.error && <Alert type="error" message="Eval thất bại" description={report.error} />}
        {report?.suites.map((suite) => <section className="training-eval-suite" key={suite.name}>
          <h4>{suite.name} · {suite.samples.toLocaleString("vi-VN")} mẫu · {suite.invalid_predictions} output không hợp lệ</h4>
          <div className="training-stats">{SCORE_LABELS.map(({ key, label }) => typeof suite[key] === "number" &&
            <div className="training-stat" key={key}><span>{label}</span><strong>{Number(suite[key]).toFixed(4)}</strong></div>)}</div>
        </section>)}
        {report && <details><summary>Báo cáo JSON · Test SHA-256 {report.test_sha256.slice(0, 12)}</summary><pre className="training-log">{JSON.stringify(report, null, 2)}</pre></details>}
      </article>;
    })}
  </section>;
}
