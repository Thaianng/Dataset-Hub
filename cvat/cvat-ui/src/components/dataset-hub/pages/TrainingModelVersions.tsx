import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { getTrainingModelVersions } from "../api/client";
import { formatModelMetric as number, IDP_PLAYGROUND_URL } from "../api/training-model-versions";
import type { DlaEvaluation, KieBenchmark, ModelVersion } from "../api/training-model-versions";
import TrainingKieBenchmark from "./TrainingKieBenchmark";
import "./training-model-versions.css";

const DLA_METRICS: Record<string, { label: string; direction: string; digits: number }> = {
  failed_pages: { label: translate("Trang lỗi"), direction: "↓", digits: 0 },
  detection_f1_075: { label: translate("Detection F1@0.75"), direction: "↑", digits: 4 },
  macro_label_f1: { label: translate("Macro label F1"), direction: "↑", digits: 4 },
  cer: { label: "CER", direction: "↓", digits: 4 },
  teds: { label: "TEDS", direction: "↑", digits: 4 },
  table_shape_accuracy: { label: translate("Đúng shape bảng"), direction: "↑", digits: 4 },
  kendall_tau: { label: translate("Kendall tau"), direction: "↑", digits: 4 },
};

function DlaResults({ evaluation }: { evaluation: DlaEvaluation | null }): React.JSX.Element {
  if (!evaluation) return <p className="model-empty">{translate("Chưa có báo cáo đánh giá chuẩn hoá.")}</p>;
  return <>
    {evaluation.warning && <p className="model-warning">{evaluation.warning}</p>}
    <div className="eval-suites">{evaluation.suites.map((suite) => <article className="eval-suite"
      key={suite.key} data-testid={`model-eval-suite-${suite.key}`}>
      <div className="eval-suite-head"><b>{suite.name}</b><span>{number(suite.pages, 0)}{` ${translate("trang")}`}</span>
        {suite.noise && <i className="noise">{translate("NHIỄU")}</i>}</div>
      <div className="metric-grid">{Object.entries(suite.metrics).map(([key, value]) => {
        const meta = DLA_METRICS[key];
        return <div key={key} data-testid={`model-eval-metric-${key}`}><span>{meta?.label ?? key} <em
          className="eval-dir">{meta?.direction}</em></span><b>{number(value, meta?.digits ?? 4)}</b></div>;
      })}</div>
    </article>)}</div>
    <p className="eval-legend">{translate("↑ cao là tốt · ↓ thấp là tốt")}</p>
  </>;
}

function VersionCard({ version, bench }: { version: ModelVersion; bench: KieBenchmark }): React.JSX.Element {
  const [collapsed, setCollapsed] = useState(false);
  const { train, validation } = version.data;
  const datasets = Object.entries(train.datasets ?? {}).sort((a, b) => b[1] - a[1]);
  const largest = datasets[0]?.[1] ?? 0;
  const bodyId = `model-version-body-${version.task}-${version.version_id}`;
  return <article className={`model-card${collapsed ? " collapsed" : ""}`}
    data-testid={`model-version-${version.version_id}`}>
    <header><div><h3>{version.version_id}</h3><span>{version.model_name} · {version.created}</span></div>
      <i className="model-status">{version.status}</i>
      <button type="button" className="model-toggle" data-testid={`model-toggle-${version.version_id}`}
        aria-expanded={!collapsed} aria-controls={bodyId} aria-label={`${collapsed ? translate("Hiện") : translate("Ẩn")} ${version.version_id}`}
        onClick={() => setCollapsed(!collapsed)}>{collapsed ? translate("Hiện") : translate("Ẩn")}</button></header>
    <div id={bodyId} className="model-body" hidden={collapsed}>
      <div className="model-kpis">
        <div><span>{translate("Mẫu train")}</span><b>{number(train.samples, 0)}</b></div>
        <div><span>{translate("Validation")}</span><b>{number(validation.samples, 0)}</b></div>
        {version.task === "dla" && <div><span>{translate("Layout boxes")}</span><b>{number(train.layout_boxes, 0)}</b></div>}
        <div><span>{translate("Dataset")}</span><b>{number(train.datasets === null ? null : datasets.length, 0)}</b></div>
        <div><span>{translate("Epoch / step")}</span><b>{number(version.training.epochs, 1)} / {
          number(version.training.steps, 0)}</b></div>
        <div><span>{translate("Eval loss")}</span><b>{number(version.training.eval_loss, 4)}</b></div>
      </div>
      {datasets.length > 0 ? <details className="dataset-detail" open={version.status === "đang phục vụ"}>
        <summary data-testid={`model-datasets-${version.version_id}`}>{translate("Dữ liệu train theo folder / dataset")}</summary>
        <div className="dataset-bars">{datasets.map(([name, count]) => <div key={name}>
          <span title={name}>{name}</span><i aria-hidden="true"><em style={{
            width: `${largest > 0 ? Math.max(1, (100 * count) / largest) : 0}%`,
          }} /></i><b>{number(count, 0)}</b></div>)}</div>
      </details> : <p className="model-empty">{translate("Version này chưa lưu chi tiết dataset.")}</p>}
      <section className="model-evaluation"><h4>{translate("Kết quả đánh giá")}</h4>
        {version.task === "kie" ? <TrainingKieBenchmark version={version.version_id} bench={bench} /> :
          <DlaResults evaluation={version.evaluation} />}
      </section>
    </div>
  </article>;
}

export default function TrainingModelVersions(): React.JSX.Element {
  const [task, setTask] = useState<ModelVersion["task"]>("dla");
  const catalog = useQuery({
    queryKey: ["training", "model-versions"], queryFn: getTrainingModelVersions, retry: false,
  });
  const versions = catalog.data?.versions.filter((version) => version.task === task);
  return <section className="training-model-versions" data-testid="training-model-versions">
    <header className="models-head">
      <div><h2>{translate("Phiên bản model & dữ liệu training")}</h2>
        <p>{translate("So sánh checkpoint, snapshot dữ liệu và kết quả đánh giá trên cùng một màn hình.")}</p></div>
      <div className="models-tabs" role="group" aria-label={translate("Tác vụ model")}>
        {(["dla", "kie"] as const).map((value) => <button type="button" key={value}
          className={value === task ? "active" : ""} aria-pressed={value === task}
          data-testid={`model-task-${value}`} onClick={() => setTask(value)}>{value.toUpperCase()}</button>)}
      </div>
      <span className="models-count" role="status">{versions && formatMessage("{0} phiên bản {1} trong model registry", [String(versions.length), String(task.toUpperCase())])}</span>
      <Button icon={<ReloadOutlined />} aria-label={translate("Làm mới phiên bản model")} data-testid="model-versions-refresh"
        loading={catalog.isFetching} onClick={() => { void catalog.refetch(); }} />
    </header>
    {catalog.isPending && <Skeleton active paragraph={{ rows: 6 }} />}
    {catalog.error && <Alert type="error" showIcon message={translate("Không tải được phiên bản model")} description={catalog.error.message} />}
    {catalog.data && <div className="models-content">{versions?.map((version) => (
      <VersionCard key={`${version.task}-${version.version_id}`} version={version} bench={catalog.data.kie_bench} />
    ))}
    {versions?.length === 0 && <p className="model-empty">{`${translate("Registry chưa có phiên bản")} `}{task.toUpperCase()}.</p>}
    </div>}
    <a className="model-source" href={`${IDP_PLAYGROUND_URL}/#models`} target="_blank" rel="noopener noreferrer">{translate("Snapshot: IDP-Training-Pipeline · Đối chiếu IDP Playground")}</a>
  </section>;
}
