import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Tag } from "antd";
import { CloudDownloadOutlined, LineChartOutlined, PlayCircleOutlined } from "@ant-design/icons";
import { getPrepareStatus, startPrepare, startTraining } from "../api/client";
import type { PrepareStatus, TrainingPlan, TrainingRun } from "../api/client";

const LABELS: Record<PrepareStatus["state"], [string, string]> = {
  none: ["Chưa chuẩn bị", "default"],
  queued: ["Đang xếp hàng", "processing"],
  running: ["Đang tải dữ liệu", "processing"],
  succeeded: ["Dữ liệu sẵn sàng", "success"],
  failed: ["Lỗi", "error"],
};

function size(bytes: number | null): string | null {
  if (bytes === null) return null;
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1; }
  return `${value.toFixed(unit ? 1 : 0)} ${units[unit]}`;
}

// `run` is this plan's run directory in the workspace, if it was ever trained; `onMonitor` opens it on the monitor.
export default function TrainingPrepare({ plan, run, onMonitor }: {
  plan: TrainingPlan; run?: TrainingRun; onMonitor: (name: string) => void;
}): React.JSX.Element {
  const cache = useQueryClient();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [launching, setLaunching] = useState(false);
  const key = ["training", "prepare", plan.id];
  const status = useQuery({
    queryKey: key,
    queryFn: () => getPrepareStatus(plan.id),
    enabled: !!plan.prepare_started_at,
    retry: false,
    refetchInterval: (query) => (["queued", "running"].includes(query.state.data?.state ?? "") ? 5000 : false),
  });
  const { data } = status;
  const active = data?.state === "queued" || data?.state === "running";
  async function start(): Promise<void> {
    setBusy(true); setError("");
    try {
      cache.setQueryData(key, await startPrepare(plan.id));
      await cache.invalidateQueries({ queryKey: ["training", "plans"] });
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }
  async function train(): Promise<void> {
    setLaunching(true); setError("");
    try {
      const launch = await startTraining(plan.id);
      await Promise.all([cache.invalidateQueries({ queryKey: ["training", "runs"] }),
        cache.invalidateQueries({ queryKey: ["training", "run", launch.run] }),
        cache.invalidateQueries({ queryKey: key }), cache.invalidateQueries({ queryKey: ["training", "plans"] })]);
      onMonitor(launch.run);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setLaunching(false);
    }
  }
  const [label, color] = LABELS[data?.state ?? "none"];
  const bytes = size(data?.data_bytes ?? null);
  return <div className="training-prepare" data-testid={`training-prepare-${plan.id}`}>
    <div className="training-prepare-row">
      <Tag color={color} data-testid={`training-prepare-state-${plan.id}`}>{label}</Tag>
      {data?.step && data.state !== "succeeded" && <span className="training-hint">{data.step}</span>}
      {bytes && <span className="training-hint">{bytes}</span>}
      {data?.started_by && data.started_at && <span className="training-hint">
        bởi {data.started_by} · {new Date(data.started_at).toLocaleString("vi-VN")}</span>}
      {status.isFetching && !data && <span className="training-hint" role="status">Đang đọc trạng thái…</span>}
      <Button size="small" icon={<CloudDownloadOutlined />} loading={busy} disabled={active || !!run?.running}
        data-testid={`training-prepare-start-${plan.id}`} onClick={() => { void start(); }}>
        {data && data.state !== "none" ? "Chuẩn bị lại" : "Chuẩn bị dữ liệu"}</Button>
      {run?.running ?
        <Button size="small" type="primary" icon={<LineChartOutlined />} data-testid={`training-watch-${plan.id}`}
          onClick={() => onMonitor(plan.id)}>Đang train · Theo dõi</Button> :
        <Button size="small" type="primary" icon={<PlayCircleOutlined />} loading={launching}
          data-testid={`training-train-${plan.id}`} onClick={() => { void train(); }}>Train</Button>}
      {run && !run.running && <Button size="small" type="link" onClick={() => onMonitor(plan.id)}
      >Xem lượt trước</Button>}
    </div>
    {(error || status.error) && <Alert type="error" showIcon message={error || status.error?.message} />}
    {data?.log_tail && <details open={data.state === "failed"}>
      <summary>Nhật ký</summary><pre className="training-log">{data.log_tail}</pre></details>}
  </div>;
}
