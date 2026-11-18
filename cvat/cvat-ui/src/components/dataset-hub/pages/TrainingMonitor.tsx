import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Popconfirm, Progress, Tag,
} from "antd";
import { StopOutlined } from "@ant-design/icons";
import {
  Chart as ChartJS, CategoryScale, Filler, Legend, LinearScale, LineElement, PointElement, Tooltip,
} from "chart.js";
import type { ChartOptions, Plugin } from "chart.js";
import { Line } from "react-chartjs-2";
import { getTrainingRunMetrics, stopTrainingRun } from "../api/client";
import type { MetricPoint, RunMetrics, RunPhase } from "../api/client";
import ModelPublication from "./ModelPublication";

ChartJS.register(CategoryScale, LinearScale, LineElement, PointElement, Tooltip, Legend, Filler);

// Categorical slots 1–2 of the reference palette, validated on the Hub surface #fffdf8 (all checks pass).
const TRAIN = "#2a78d6";
const EVAL = "#eb6834";
const INK_MUTED = "#625f55";
const GRID = "rgba(31, 30, 25, 0.08)";

// Vertical guide at the hovered step, so train and eval values line up.
const crosshair: Plugin<"line"> = {
  id: "trainingCrosshair",
  afterDatasetsDraw(chart) {
    const active = chart.tooltip?.getActiveElements();
    if (!active?.length) return;
    const { ctx, chartArea } = chart;
    ctx.save();
    ctx.strokeStyle = "rgba(31, 30, 25, 0.35)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(active[0].element.x, chartArea.top);
    ctx.lineTo(active[0].element.x, chartArea.bottom);
    ctx.stroke();
    ctx.restore();
  },
};

type Series = { label: string; color: string; value: (point: MetricPoint) => number | null; sparse?: boolean };

function MetricChart({
  title, points, series, format,
}: {
  title: string; points: MetricPoint[]; series: Series[]; format: (value: number) => string;
}): React.JSX.Element {
  const shown = series.filter((item) => points.some((point) => item.value(point) !== null));
  if (!shown.length) return null;
  const data = {
    datasets: shown.map((item) => ({
      label: item.label,
      data: points.filter((point) => item.value(point) !== null).map((point) => ({
        x: point.step,
        y:
         item.value(point) as number,
      })),
      borderColor: item.color,
      backgroundColor: item.color,
      borderWidth: 2,
      // Evaluation happens every few hundred steps: mark each one; the dense train line needs no markers.
      pointRadius: item.sparse ? 4 : 0,
      pointHoverRadius: 5,
      pointBorderColor: "#fffdf8",
      pointBorderWidth: 2,
      borderDash: item.sparse ? [5, 3] : [],
      tension: 0,
    })),
  };
  const options: ChartOptions<"line"> = {
    animation: false,
    maintainAspectRatio: false,
    parsing: false,
    interaction: { mode: "nearest", intersect: false, axis: "x" },
    plugins: {
      legend: {
        display: shown.length > 1,
        position: "top",
        align: "end",
        labels: {
          boxWidth: 12, boxHeight: 2, color: INK_MUTED, font: { size: 12 },
        },
      },
      tooltip: {
        callbacks: {
          title: (items) => formatMessage("Bước {0}", [String(items[0]?.parsed.x)]),
          label: (item) => ` ${item.dataset.label}: ${format(item.parsed.y ?? 0)}`,
        },
      },
    },
    scales: {
      x: {
        type: "linear",
        title: {
          display: true, text: translate("Bước"), color: INK_MUTED, font: { size: 11 },
        },
        grid: { color: GRID },
        border: { display: false },
        ticks: { color: INK_MUTED, font: { size: 11 }, precision: 0 },
      },
      y: {
        grid: { color: GRID },
        border: { display: false },
        ticks: {
          color: INK_MUTED, font: { size: 11 }, maxTicksLimit: 5, callback: (value) => format(Number(value)),
        },
      },
    },
  };
  return <figure className="training-chart" data-testid={`training-chart-${title}`}>
    <figcaption>{title}</figcaption>
    <div className="training-chart-canvas"><Line data={data} options={options} plugins={[crosshair]} /></div>
  </figure>;
}

const fixed = (digits: number) => (value: number) => value.toFixed(digits);
const percent = (value: number): string => `${(value * 100).toFixed(1)}%`;
const scientific = (value: number): string => (value === 0 ? "0" : value.toExponential(1));

function latest(points: MetricPoint[], pick: (point: MetricPoint) => number | null): number | null {
  for (let index = points.length - 1; index >= 0; index -= 1) {
    const value = pick(points[index]);
    if (value !== null) return value;
  }
  return null;
}

function Stat({ label, value }: { label: string; value: string }): React.JSX.Element {
  return <div className="training-stat"><span>{label}</span><strong>{value}</strong></div>;
}

const PHASES: Record<RunPhase, [string, string]> = {
  waiting_data: ["Đang tải dữ liệu", "processing"],
  starting: ["Đang khởi động", "processing"],
  training: ["Đang train", "processing"],
  evaluating: ["Đang eval", "processing"],
  finished: ["Hoàn tất", "success"],
  failed: ["Lỗi", "error"],
  stopped: ["Đã dừng", "default"],
};

// What the run is doing before the first logging step puts a point on the charts.
const WAITING: Partial<Record<RunPhase, string>> = {
  waiting_data: translate("Đang tải các phiên bản dữ liệu vào workspace; training tự bắt đầu khi tải xong."),
  starting: translate("Đang khởi động training. Xem log để biết tiến trình; biểu đồ xuất hiện khi có dữ liệu metrics."),
  evaluating: translate("Training đã xong. Đang sinh câu trả lời trên tập test; xem kết quả tại tab Model & Eval."),
};

function StopButton({ metrics }: { metrics: RunMetrics }): React.JSX.Element {
  const cache = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function stop(): Promise<void> {
    setBusy(true); setError("");
    try {
      await stopTrainingRun(metrics.name);
      await Promise.all([cache.invalidateQueries({ queryKey: ["training", "run", metrics.name] }),
        cache.invalidateQueries({ queryKey: ["training", "runs"] }), cache.invalidateQueries({
          queryKey:
           ["training", "gpus"],
        })]);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }
  const waiting = metrics.phase === "waiting_data";
  return <>
    <Popconfirm title={waiting ? translate("Huỷ lượt train này?") : translate("Dừng lượt train này?")} okText={waiting ? translate("Huỷ lượt") :
      translate("Dừng")} cancelText={translate("Không")}
    okButtonProps={{ danger: true, id: "training-confirm-stop" }} onConfirm={() => stop()}
    description={waiting ? translate("Dữ liệu vẫn tiếp tục tải; training sẽ không tự bắt đầu.") :
      translate("Tiến trình training bị dừng; các checkpoint đã lưu vẫn giữ nguyên.")}>
      <Button size="small" danger icon={<StopOutlined />} loading={busy} data-testid="training-run-stop">
        {waiting ? translate("Huỷ") : translate("Dừng")}</Button>
    </Popconfirm>
    {error && <Alert type="error" showIcon message={error} />}
  </>;
}

function RunView({ metrics }: { metrics: RunMetrics }): React.JSX.Element {
  const { points } = metrics;
  const progress = metrics.step && metrics.max_steps ? Math.round((metrics.step * 100) / metrics.max_steps) : 0;
  const loss = latest(points, (point) => point.loss);
  const evalLoss = latest(points, (point) => point.eval_loss);
  const evalAcc = latest(points, (point) => point.eval_token_acc);
  const [phaseLabel, phaseColor] = PHASES[metrics.phase];
  const waiting = WAITING[metrics.phase];
  return <>
    <div className="training-monitor-status">
      <Tag color={phaseColor} data-testid="training-run-phase">{phaseLabel}
        {metrics.phase === "failed" && metrics.exit_code !== null && formatMessage("· mã {0}", [String(metrics.exit_code)])}</Tag>
      {points.length > 0 && <>
        <Progress percent={progress} size="small" showInfo={false} status={metrics.phase === "failed" ? "exception" :
          metrics.running ? "active" : "normal"} />
        <strong className="training-monitor-steps">{metrics.step ?? 0}/{metrics.max_steps ?? "?"}{` ${translate("bước")}`}</strong>
      </>}
      {metrics.devices && <span className="training-hint">{metrics.devices}</span>}
      {metrics.running && <StopButton metrics={metrics} />}
    </div>
    <ModelPublication metrics={metrics} />
    {waiting && <p className="training-hint" role="status">{waiting}</p>}
    <details data-testid="training-run-config"><summary>{translate("Cấu hình & dữ liệu của lượt train")}</summary>
      <dl className="training-config">{Object.entries(metrics.config).map(([key, value]) => <div key={key}><dt>{key}
      </dt><dd>{typeof value === "object" ? JSON.stringify(value) : String(value)}</dd></div>)}</dl>
      {metrics.sources?.map((source) => <p className="training-hint" key={source.dataset_id}>
        <code>{source.dataset_id}</code> · {source.version}{` ${translate("· lấy")} `}{source.take_percent}{`${translate("% · train/val/test:")} `}{
          source.train}/{source.val}/{source.test}%
      </p>)}
      <p className="training-hint">{`${translate("Thư mục kết quả trên Coder:")} `}<code>{metrics.artifact_directory}</code></p>
      <p className=
        "training-hint">{translate("Giữ log, cấu hình, biểu đồ và checkpoint đã lưu. Eval tự chạy sau SFT trên tập test riêng; báo cáo nằm ở tab Model & Eval.")}</p>
    </details>
    {!points.length && metrics.log_tail && <pre className="training-log" data-testid="training-run-log">{
      metrics.log_tail}</pre>}
    {points.length > 0 && <>
      <div className="training-stats">
        <Stat label={translate("Đã chạy")} value={metrics.elapsed ?? "—"} />
        <Stat label={translate("Còn lại")} value={metrics.running ? metrics.remaining ?? "—" : "—"} />
        <Stat label={translate("Train loss")} value={loss === null ? "—" : loss.toFixed(4)} />
        <Stat label={translate("Eval loss")} value={evalLoss === null ? "—" : evalLoss.toFixed(4)} />
        <Stat label={translate("Eval token acc")} value={evalAcc === null ? "—" : percent(evalAcc)} />
      </div>
      <div className="training-charts">
        <MetricChart title={translate("Loss")} points={points} format={fixed(3)} series={[
          { label: translate("train"), color: TRAIN, value: (point) => point.loss },
          {
            label: translate("eval"), color: EVAL, value: (point) => point.eval_loss, sparse: true,
          }]} />
        <MetricChart title={translate("Token accuracy")} points={points} format={percent} series={[
          { label: translate("train"), color: TRAIN, value: (point) => point.token_acc },
          {
            label: translate("eval"), color: EVAL, value: (point) => point.eval_token_acc, sparse: true,
          }]} />
        <MetricChart title={translate("Learning rate")} points={points} format={scientific}
          series={[{ label: translate("learning rate"), color: TRAIN, value: (point) => point.learning_rate }]} />
        <MetricChart title={translate("Grad norm")} points={points} format={fixed(2)}
          series={[{ label: translate("grad norm"), color: TRAIN, value: (point) => point.grad_norm }]} />
      </div>
      {(metrics.best_checkpoint || metrics.last_checkpoint) && <p className="training-hint">{`${translate("Checkpoint tốt nhất:")} `}<code>{metrics.best_checkpoint ?? "—"}</code>{` ${translate("· cuối cùng:")} `}<code>{
        metrics.last_checkpoint ?? "—"}</code></p>}
      <details><summary>{translate("Bảng số liệu")}</summary>
        <div className="training-table-wrap"><table className="training-table">
          <thead><tr><th>{translate("Bước")}</th><th>{translate("Loss")}</th><th>{translate("Eval loss")}</th><th>{translate("Token acc")}</th><th>{translate("Eval acc")}</th><th>LR</th>
            <th>{translate("Grad norm")}</th><th>VRAM (GiB)</th></tr></thead>
          <tbody>{points.map((point, index) => <tr key={`${point.step}-${index}`}>
            <td>{point.step}</td><td>{point.loss?.toFixed(4) ?? ""}</td><td>{point.eval_loss?.toFixed(4) ?? ""}</td>
            <td>{point.token_acc === null ? "" : percent(point.token_acc)}</td>
            <td>{point.eval_token_acc === null ? "" : percent(point.eval_token_acc)}</td>
            <td>{point.learning_rate === null ? "" : scientific(point.learning_rate)}</td>
            <td>{point.grad_norm?.toFixed(3) ?? ""}</td><td>{point.memory_gib ?? ""}</td></tr>)}</tbody>
        </table></div>
      </details>
      {metrics.log_tail && <details open={metrics.phase === "failed"}>
        <summary>{translate("Nhật ký")}</summary><pre className="training-log">{metrics.log_tail}</pre></details>}
    </>}
  </>;
}

export default function TrainingMonitor({ selected }: { selected: string }): React.JSX.Element {
  const metrics = useQuery({
    queryKey: ["training", "run", selected],
    queryFn: () => getTrainingRunMetrics(selected),
    retry: false,
    refetchInterval: (query) => (query.state.data?.phase === "training" ? 10000 : query.state.data?.running ? 5000 :
      false),
  });
  return <section className="training-card training-monitor" data-testid="training-monitor">
    <div className="training-gpu-summary">
      <h3>{translate("Tiến trình & kết quả")}</h3>
      {metrics.data?.running && <span className="training-hint">{`${translate("tự làm mới mỗi")} `}{metrics.data.phase === "training" ? 10 : 5}{` ${translate("giây")}`}</span>}
    </div>
    {metrics.error && <Alert type="error" message={metrics.error.message} />}
    {metrics.isPending && <p role="status">{translate("Đang đọc số liệu…")}</p>}
    {metrics.data && <RunView metrics={metrics.data} />}
  </section>;
}
