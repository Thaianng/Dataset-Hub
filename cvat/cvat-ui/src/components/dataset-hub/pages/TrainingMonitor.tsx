import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Popconfirm, Progress, Select, Tag } from "antd";
import { StopOutlined } from "@ant-design/icons";
import {
  Chart as ChartJS, CategoryScale, Filler, Legend, LinearScale, LineElement, PointElement, Tooltip,
} from "chart.js";
import type { ChartOptions, Plugin } from "chart.js";
import { Line } from "react-chartjs-2";
import { getTrainingRunMetrics, getTrainingRuns, stopTrainingRun } from "../api/client";
import type { MetricPoint, RunMetrics, RunPhase } from "../api/client";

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

function MetricChart({ title, points, series, format }: {
  title: string; points: MetricPoint[]; series: Series[]; format: (value: number) => string;
}) {
  const shown = series.filter((item) => points.some((point) => item.value(point) !== null));
  if (!shown.length) return null;
  const data = {
    datasets: shown.map((item) => ({
      label: item.label,
      data: points.filter((point) => item.value(point) !== null).map((point) => ({ x: point.step, y: item.value(point) as number })),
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
      legend: { display: shown.length > 1, position: "top", align: "end",
        labels: { boxWidth: 12, boxHeight: 2, color: INK_MUTED, font: { size: 12 } } },
      tooltip: { callbacks: {
        title: (items) => `Bước ${items[0]?.parsed.x}`,
        label: (item) => ` ${item.dataset.label}: ${format(item.parsed.y ?? 0)}`,
      } },
    },
    scales: {
      x: { type: "linear", title: { display: true, text: "Bước", color: INK_MUTED, font: { size: 11 } },
        grid: { color: GRID }, border: { display: false }, ticks: { color: INK_MUTED, font: { size: 11 }, precision: 0 } },
      y: { grid: { color: GRID }, border: { display: false },
        ticks: { color: INK_MUTED, font: { size: 11 }, maxTicksLimit: 5, callback: (value) => format(Number(value)) } },
    },
  };
  return <figure className="training-chart" data-testid={`training-chart-${title}`}>
    <figcaption>{title}</figcaption>
    <div className="training-chart-canvas"><Line data={data} options={options} plugins={[crosshair]} /></div>
  </figure>;
}

const fixed = (digits: number) => (value: number) => value.toFixed(digits);
const percent = (value: number) => `${(value * 100).toFixed(1)}%`;
const scientific = (value: number) => (value === 0 ? "0" : value.toExponential(1));

function latest(points: MetricPoint[], pick: (point: MetricPoint) => number | null): number | null {
  for (let index = points.length - 1; index >= 0; index -= 1) {
    const value = pick(points[index]);
    if (value !== null) return value;
  }
  return null;
}

function Stat({ label, value }: { label: string; value: string }) {
  return <div className="training-stat"><span>{label}</span><strong>{value}</strong></div>;
}

const PHASES: Record<RunPhase, [string, string]> = {
  waiting_data: ["Đang tải dữ liệu", "processing"],
  starting: ["Đang khởi động", "processing"],
  training: ["Đang train", "processing"],
  finished: ["Hoàn tất", "success"],
  failed: ["Lỗi", "error"],
  stopped: ["Đã dừng", "default"],
};

// What the run is doing before the first logging step puts a point on the charts.
const WAITING: Partial<Record<RunPhase, string>> = {
  waiting_data: "Đang tải các phiên bản dữ liệu vào workspace; training tự bắt đầu khi tải xong.",
  starting: "Đang chia dữ liệu train/val/test, tải model và nạp lên GPU. Biểu đồ xuất hiện sau bước log đầu tiên.",
};

function StopButton({ metrics }: { metrics: RunMetrics }) {
  const cache = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function stop(): Promise<void> {
    setBusy(true); setError("");
    try {
      await stopTrainingRun(metrics.name);
      await Promise.all([cache.invalidateQueries({ queryKey: ["training", "run", metrics.name] }),
        cache.invalidateQueries({ queryKey: ["training", "runs"] }), cache.invalidateQueries({ queryKey: ["training", "gpus"] })]);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }
  const waiting = metrics.phase === "waiting_data";
  return <>
    <Popconfirm title={waiting ? "Huỷ lượt train này?" : "Dừng lượt train này?"} okText={waiting ? "Huỷ lượt" : "Dừng"} cancelText="Không"
      okButtonProps={{ danger: true, id: "training-confirm-stop" }} onConfirm={() => stop()}
      description={waiting ? "Dữ liệu vẫn tiếp tục tải; training sẽ không tự bắt đầu."
        : "ms-swift bị dừng ngay; các checkpoint đã lưu vẫn giữ nguyên."}>
      <Button size="small" danger icon={<StopOutlined />} loading={busy} data-testid="training-run-stop">
        {waiting ? "Huỷ" : "Dừng"}</Button>
    </Popconfirm>
    {error && <Alert type="error" showIcon message={error} />}
  </>;
}

function RunView({ metrics }: { metrics: RunMetrics }) {
  const { points } = metrics;
  const progress = metrics.step && metrics.max_steps ? Math.round(metrics.step * 100 / metrics.max_steps) : 0;
  const loss = latest(points, (point) => point.loss);
  const evalLoss = latest(points, (point) => point.eval_loss);
  const evalAcc = latest(points, (point) => point.eval_token_acc);
  const [phaseLabel, phaseColor] = PHASES[metrics.phase];
  const waiting = WAITING[metrics.phase];
  return <>
    <div className="training-monitor-status">
      <Tag color={phaseColor} data-testid="training-run-phase">{phaseLabel}
        {metrics.phase === "failed" && metrics.exit_code !== null && ` · mã ${metrics.exit_code}`}</Tag>
      {points.length > 0 && <>
        <Progress percent={progress} size="small" showInfo={false} status={metrics.phase === "failed" ? "exception"
          : metrics.running ? "active" : "normal"} />
        <strong className="training-monitor-steps">{metrics.step ?? 0}/{metrics.max_steps ?? "?"} bước</strong>
      </>}
      {metrics.devices && <span className="training-hint">{metrics.devices}</span>}
      {metrics.running && <StopButton metrics={metrics} />}
    </div>
    {waiting && <p className="training-hint" role="status">{waiting}</p>}
    <details data-testid="training-run-config"><summary>Cấu hình & dữ liệu của lượt train</summary>
      <dl className="training-config">{Object.entries(metrics.config).map(([key, value]) =>
        <div key={key}><dt>{key}</dt><dd>{typeof value === "object" ? JSON.stringify(value) : String(value)}</dd></div>)}</dl>
      {metrics.sources?.map((source) => <p className="training-hint" key={source.dataset_id}>
        <code>{source.dataset_id}</code> · {source.version} · lấy {source.take_percent}% · train/val/test: {source.train}/{source.val}/{source.test}%
      </p>)}
      <p className="training-hint">Thư mục kết quả trên Coder: <code>{metrics.artifact_directory}</code></p>
      <p className="training-hint">Giữ log, cấu hình, biểu đồ và checkpoint đã lưu khi kết thúc hoặc dừng. Tập test được xuất riêng; lượt SFT này chưa chạy đánh giá test.</p>
    </details>
    {!points.length && metrics.log_tail && <pre className="training-log" data-testid="training-run-log">{metrics.log_tail}</pre>}
    {points.length > 0 && <>
      <div className="training-stats">
        <Stat label="Đã chạy" value={metrics.elapsed ?? "—"} />
        <Stat label="Còn lại" value={metrics.running ? metrics.remaining ?? "—" : "—"} />
        <Stat label="Train loss" value={loss === null ? "—" : loss.toFixed(4)} />
        <Stat label="Eval loss" value={evalLoss === null ? "—" : evalLoss.toFixed(4)} />
        <Stat label="Eval token acc" value={evalAcc === null ? "—" : percent(evalAcc)} />
      </div>
      <div className="training-charts">
        <MetricChart title="Loss" points={points} format={fixed(3)} series={[
          { label: "train", color: TRAIN, value: (point) => point.loss },
          { label: "eval", color: EVAL, value: (point) => point.eval_loss, sparse: true }]} />
        <MetricChart title="Token accuracy" points={points} format={percent} series={[
          { label: "train", color: TRAIN, value: (point) => point.token_acc },
          { label: "eval", color: EVAL, value: (point) => point.eval_token_acc, sparse: true }]} />
        <MetricChart title="Learning rate" points={points} format={scientific}
          series={[{ label: "learning rate", color: TRAIN, value: (point) => point.learning_rate }]} />
        <MetricChart title="Grad norm" points={points} format={fixed(2)}
          series={[{ label: "grad norm", color: TRAIN, value: (point) => point.grad_norm }]} />
      </div>
      {(metrics.best_checkpoint || metrics.last_checkpoint) && <p className="training-hint">
        Checkpoint tốt nhất: <code>{metrics.best_checkpoint ?? "—"}</code> · cuối cùng: <code>{metrics.last_checkpoint ?? "—"}</code></p>}
      <details><summary>Bảng số liệu</summary>
        <div className="training-table-wrap"><table className="training-table">
          <thead><tr><th>Bước</th><th>Loss</th><th>Eval loss</th><th>Token acc</th><th>Eval acc</th><th>LR</th><th>Grad norm</th><th>VRAM (GiB)</th></tr></thead>
          <tbody>{points.map((point, index) => <tr key={`${point.step}-${index}`}>
            <td>{point.step}</td><td>{point.loss?.toFixed(4) ?? ""}</td><td>{point.eval_loss?.toFixed(4) ?? ""}</td>
            <td>{point.token_acc === null ? "" : percent(point.token_acc)}</td>
            <td>{point.eval_token_acc === null ? "" : percent(point.eval_token_acc)}</td>
            <td>{point.learning_rate === null ? "" : scientific(point.learning_rate)}</td>
            <td>{point.grad_norm?.toFixed(3) ?? ""}</td><td>{point.memory_gib ?? ""}</td></tr>)}</tbody>
        </table></div>
      </details>
      {metrics.log_tail && <details open={metrics.phase === "failed"}>
        <summary>Nhật ký</summary><pre className="training-log">{metrics.log_tail}</pre></details>}
    </>}
  </>;
}

export default function TrainingMonitor({ selected, onSelect }: { selected?: string; onSelect: (name: string) => void }) {
  const runs = useQuery({ queryKey: ["training", "runs"], queryFn: getTrainingRuns, retry: false,
    refetchInterval: (query) => (query.state.data?.some((run) => run.running) ? 10000 : 30000) });
  const name = selected ?? runs.data?.[0]?.name;
  const metrics = useQuery({ queryKey: ["training", "run", name], queryFn: () => getTrainingRunMetrics(name as string),
    enabled: !!name, retry: false,
    refetchInterval: (query) => (query.state.data?.phase === "training" ? 10000 : query.state.data?.running ? 5000 : false) });
  const options = useMemo(() => {
    const items = (runs.data ?? []).map((run) => ({ value: run.name,
      label: `${run.plan_name ?? run.name} · ${new Date(run.updated_at).toLocaleString("vi-VN")} · ${PHASES[run.phase][0].toLowerCase()}${run.step && run.max_steps ? ` · ${run.step}/${run.max_steps}` : ""}` }));
    // A run just started from Hub may not be in a list fetched a moment earlier.
    return name && !items.some((item) => item.value === name) ? [{ value: name, label: name }, ...items] : items;
  }, [runs.data, name]);
  return <section className="training-card training-monitor" data-testid="training-monitor">
    <div className="training-gpu-summary">
      <h3>Theo dõi training</h3>
      {options.length > 0 && <Select aria-label="Lượt training" data-testid="training-run-select" value={name} options={options}
        onChange={(value: string) => onSelect(value)} className="training-run-select" />}
      {metrics.data?.running && <span className="training-hint">
        tự làm mới mỗi {metrics.data.phase === "training" ? 10 : 5} giây</span>}
    </div>
    {runs.error && <Alert type="error" message={`Không đọc được danh sách lượt train: ${runs.error.message}`} />}
    {runs.isPending && !name && <p role="status">Đang tìm các lượt train…</p>}
    {runs.data && !runs.data.length && !name && <p className="training-hint">Chưa có lượt train nào. Bấm Train ở một cấu hình đã lưu.</p>}
    {metrics.error && <Alert type="error" message={metrics.error.message} />}
    {metrics.isPending && name && <p role="status">Đang đọc số liệu…</p>}
    {metrics.data && <RunView metrics={metrics.data} />}
  </section>;
}
