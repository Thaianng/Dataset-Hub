import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { Link, useHistory, useLocation } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Table, Tag,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { evaluateTrainingRun, getModelPublications, getTrainingEvaluations } from "../api/client";
import { PUBLICATION_LABELS } from "./ModelPublication";
import type {
  EvaluationReport, EvaluationSuite, TrainingPlan, TrainingRun,
} from "../api/client";
import TrainingModelUpload from "./TrainingModelUpload";

const EVAL_LABELS: Record<EvaluationReport["state"], string> = {
  succeeded: translate("Hoàn tất"), failed: translate("Lỗi"), running: translate("Đang eval"),
};
const EVAL_COLORS: Record<EvaluationReport["state"], string> = {
  succeeded: "success", failed: "error", running: "processing",
};
const SCORE_LABELS: Array<{ key: keyof EvaluationSuite; label: string }> = [
  { key: "exact_match", label: translate("Exact match ↑") }, { key: "cer", label: "CER ↓" },
  { key: "detection_precision_075", label: translate("Precision@0.75 ↑") },
  { key: "detection_recall_075", label: translate("Recall@0.75 ↑") },
  { key: "detection_f1_075", label: translate("Detection F1@0.75 ↑") },
];

export default function TrainingModels({ runs, plans, onOpen }: {
  runs: TrainingRun[]; plans: TrainingPlan[]; onOpen: (name: string) => void;
}): JSX.Element {
  const cache = useQueryClient();
  const history = useHistory();
  const requested = new URLSearchParams(useLocation().search).get("model");
  const models = runs.filter((run) => run.phase === "finished");
  const run = requested ? models.find((item) => item.name === requested) : models[0];
  const publications = useQuery({
    queryKey: ["mlops", "publications"],
    queryFn: getModelPublications,
    retry: false,
    refetchInterval: (query) => (query.state.data?.some((item) => ["waiting_training", "exporting",
      "uploading"].includes(item.state)) ? 10000 : false),
  });
  const evaluations = useQuery({
    queryKey: ["training", "evaluations"],
    queryFn: getTrainingEvaluations,
    retry: false,
    refetchInterval: (query) => (runs.some((item) => item.running) || query.state.data?.some((item) => item.state === "running") ? 10000 : false),
  });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const plan = plans.find((item) => item.id === run?.name.split("--")[0]);
  const report = evaluations.data?.find((item) => item.run_name === run?.name);
  const publication = publications.data?.find((item) => item.run_name === run?.name);
  function nameFor(item: TrainingRun): string {
    return plans.find((entry) => entry.id === item.name.split("--")[0])?.draft.name ?? item.plan_name ?? item.name;
  }
  async function evaluate(name: string): Promise<void> {
    setBusy(name); setError("");
    try {
      await evaluateTrainingRun(name);
      await cache.invalidateQueries({ queryKey: ["training", "evaluations"] });
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally { setBusy(null); }
  }
  return <section className="training-models" data-testid="training-models">
    <section className="training-card">
      <div className=
        "training-list-heading"><div><h3>{translate("Model sau training")}</h3><p>{translate("Chọn một model để xem eval và upload lên IVP.")}</p>
        </div>
        <Button icon={<ReloadOutlined />} data-testid="training-eval-refresh" onClick={() => {
          void evaluations.refetch();
        }}>{translate("Làm mới eval")}</Button></div>
      {(error || evaluations.error) && <Alert type="error" showIcon message={error || evaluations.error?.message} />}
      {publications.error && <Alert type="error" showIcon message={publications.error.message} />}
      <Table<TrainingRun> rowKey="name" dataSource={models} size="small" scroll={{ x: 650 }}
        pagination={{ pageSize: 8, hideOnSinglePage: true }} locale={{
          emptyText:
           translate("Chưa có model train hoàn tất. Theo dõi lượt chạy tại Lượt training."),
        }}
        onRow={(item) => ({
          "data-testid": `training-model-row-${item.name}`,
          className: item.name === run?.name ? "training-model-selected" : "",
        })} columns={[
          {
            title: translate("Lượt training"),
            key: "name",
            render: (_, item) => <div className="training-list-name"><strong className="training-model-name">{
              nameFor(item)}</strong>
            {item.name.includes("--") && <small>{translate("Lượt lưu trữ")}</small>}</div>,
          },
          {
            title: translate("Bước train"),
            key: "steps",
            width: 100,
            render: (_, item) => item.step?.toLocaleString("vi-VN") ?? "—",
          },
          {
            title: translate("Eval"),
            key: "eval",
            width: 130,
            render: (_, item) => {
              const evaluation = evaluations.data?.find((entry) => entry.run_name === item.name);
              return <Tag color={evaluation ? EVAL_COLORS[evaluation.state] : "default"}>
                {evaluation ? EVAL_LABELS[evaluation.state] : translate("Chưa eval")}</Tag>;
            },
          },
          {
            title: "IVP",
            key: "ivp",
            width: 230,
            render: (_, item) => {
              const entry = publications.data?.find((value) => value.run_name === item.name);
              return <span className="training-hint">{entry ? PUBLICATION_LABELS[entry.state] :
                item.name.includes("--") ? translate("Upload từ lượt gốc") : translate("Chưa upload")}</span>;
            },
          },
          {
            title: "",
            key: "select",
            width: 85,
            render: (_, item) => <Button data-testid={`training-model-select-${item.name}`}
              aria-label={formatMessage("Xem model {0}", [String(nameFor(item))])} onClick={() => history.replace(
                `/training?tab=models&model=${encodeURIComponent(item.name)}`)}>{translate("Xem")}</Button>,
          },
        ]} />
    </section>
    {requested && !run && <Alert type="error" showIcon message={
      formatMessage("Model không thuộc lượt train hoàn tất: {0}", [String(requested)])} />}
    {run && <article className="training-card training-model-detail" data-testid={`training-model-${run.name}`}>
      <div className="training-plan-head"><div><span className="training-detail-caption">{translate("MODEL ĐANG CHỌN")}</span><h3>{
        nameFor(run)}</h3>
      {nameFor(run) !== run.name && <code className="training-hint">{run.name}</code>}</div>
      <div className="training-list-actions"><Button data-testid={`training-model-open-${run.name}`} onClick={() => onOpen(run.name)}>{translate("Chi tiết training")}</Button>
        {report?.state !== "running" && <Button data-testid={`training-eval-${run.name}`}
          disabled={busy !== null} loading={busy === run.name} onClick={() => { void evaluate(run.name); }}>{
            report ? translate("Chạy lại eval") : translate("Chạy eval")}</Button>}
        {report?.state === "running" && <Tag color="processing">{translate("Đang eval")}</Tag>}
        {publication?.revision_id && publication.state !== "removed" && <Link data-testid={
          `training-model-infer-${run.name}`}
        to={
          `/infer?repository=${encodeURIComponent(publication.repository)}&revision=${encodeURIComponent(
            publication.revision_id)}${publication.deployment_id ? `&deployment=${encodeURIComponent(
            publication.deployment_id)}` : ""}`}>{translate("Deploy & infer")}</Link>}
      </div>
      </div>
      <div className="training-model-columns">
        <section className="training-evaluation-panel" aria-labelledby="training-evaluation-heading">
          <div className="training-list-heading"><h3 id="training-evaluation-heading">{translate("Đánh giá")}</h3>
            {report && <Tag color={EVAL_COLORS[report.state]}>{EVAL_LABELS[report.state]}</Tag>}</div>
          {evaluations.isPending && <p role="status">{translate("Đang đọc báo cáo eval…")}</p>}
          {!evaluations.isPending && !evaluations.error && !report && <p className=
            "training-eval-empty">{translate("Chưa có kết quả. Chạy eval để đánh giá model trên tập test.")}</p>}
          {report?.error && <Alert type="error" showIcon message={translate("Eval thất bại")} description={report.error} />}
          {report && <>
            <div className="training-eval-samples">{[{ label: translate("Train"), value: report.train_samples }, {
              label:
               translate("Val"),
              value: report.val_samples,
            }, { label: translate("Test"), value: report.samples }]
              .map(({ label, value }) => <div key={label}><span>{label}</span><strong>{
                value.toLocaleString(intlLocale)}</strong></div>)}</div>
            {report.suites.map((suite) => <section className="training-eval-suite" key={suite.name}>
              <h4>{suite.name}<span>{suite.samples}{` ${translate("mẫu")}`}</span></h4>
              {suite.invalid_predictions > 0 && <p className="training-error">{
                suite.invalid_predictions}{` ${translate("output không hợp lệ")}`}</p>}
              <div className="training-score-grid">{SCORE_LABELS.map(({ key, label }) => typeof suite[
                key] === "number" &&
                <div key={key}><span>{label}</span><strong>{Number(suite[key]).toFixed(4)}</strong></div>)}</div>
            </section>)}
            <p className="training-hint">{translate("↑ cao là tốt · ↓ thấp là tốt. So sánh model trên cùng tập test.")}</p>
            <details className="training-advanced training-eval-json"><summary>{translate("Báo cáo JSON")}</summary>
              <pre className="training-log">{JSON.stringify(report, null, 2)}</pre></details>
          </>}
          {plan && <details className="training-advanced"><summary>{translate("Nguồn dữ liệu")}</summary><div className=
            "training-prompt-fields">
            {plan.sources.map((source) => <p key={source.dataset_id}><code>{source.dataset_id}</code> · {
              source.version}<br />{`${translate("Lấy")} `}{source.take_percent}{`${translate("% · train/val/test")} `}{source.train}/{source.val}/{source.test}%<br />{`${translate("Snapshot:")} `}<code>{source.members_snapshot_id}</code><br />{`${translate("Digest:")} `}<code>{source.content_digest}
            </code></p>)}
          </div></details>}
        </section>
        {run.name.includes("--") ? <p className=
          "training-eval-empty">{translate("Lượt lưu trữ dùng chung checkpoint. Chọn lượt training gốc để upload lên IVP.")}</p> :
          <TrainingModelUpload key={run.name} name={run.name} />}
      </div>
    </article>}
  </section>;
}
