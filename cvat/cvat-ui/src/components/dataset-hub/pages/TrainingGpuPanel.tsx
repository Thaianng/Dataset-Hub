import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { Alert, Tag } from "antd";
import { CloudServerOutlined } from "@ant-design/icons";
import type { UseQueryResult } from "@tanstack/react-query";
import type { GpuCard, GpuStatus, TrainingConnection } from "../api/client";

const gib = (mib: number): string => (mib / 1024).toFixed(1);

function uptime(seconds: number | null): string {
  if (seconds === null) return translate("không rõ thời gian chạy");
  const hours = Math.floor(seconds / 3600);
  if (hours >= 24) return formatMessage("{0} ngày {1} giờ", [String(Math.floor(hours / 24)), String(hours % 24)]);
  if (hours >= 1) return formatMessage("{0} giờ {1} phút", [String(hours), String(Math.floor((seconds % 3600) / 60))]);
  return formatMessage("{0} phút", [String(Math.max(1, Math.floor(seconds / 60)))]);
}

function Meter({ label, percent, text }: { label: string; percent: number | null; text: string }): React.JSX.Element {
  const value = percent ?? 0;
  return <div className="training-meter">
    <span className="training-meter-label">{label}</span>
    <div className="training-meter-track" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100}
      aria-valuenow={value}>
      <div className={`training-meter-fill${value >= 90 ? " is-high" : ""}`} style={{
        width: `${Math.min(100,
          value)}%`,
      }} />
    </div>
    <span className="training-meter-value">{text}</span>
  </div>;
}

function GpuRow({ gpu }: { gpu: GpuCard }): React.JSX.Element {
  const memoryPercent = gpu.memory_total_mib ? Math.round((gpu.memory_used_mib * 100) / gpu.memory_total_mib) : null;
  return <article className="training-gpu" data-testid={`training-gpu-${gpu.index}`}>
    <div className="training-gpu-head">
      <strong>GPU {gpu.index}</strong><span className="training-hint">{gpu.name}</span>
      {gpu.free ? <Tag color="success">{translate("Dùng được")}</Tag> : <Tag color="warning">{gpu.reserved ? translate("Hub đang train") :
        translate("Gần đầy")}</Tag>}
      <span className="training-gpu-sensors">
        {gpu.temperature_c !== null && <span>{gpu.temperature_c}°C</span>}
        {gpu.power_w !== null && <span>{Math.round(gpu.power_w)}{gpu.power_limit_w !== null &&
           ` / ${Math.round(gpu.power_limit_w)}`} W</span>}
      </span>
    </div>
    <Meter label="VRAM" percent={memoryPercent} text={
      `${gib(gpu.memory_used_mib)} / ${gib(gpu.memory_total_mib)} GiB`} />
    <Meter label="GPU" percent={gpu.utilization_percent} text={gpu.utilization_percent === null ? "—" :
      `${gpu.utilization_percent}%`} />
    {gpu.processes.length > 0 && <ul className="training-gpu-processes" tabIndex={0}
      aria-label={formatMessage("Tiến trình GPU {0}", [String(gpu.index)])} data-testid={`training-gpu-processes-${gpu.index}`}>
      {gpu.processes.map((process) => <li key={process.pid}>
        <span className="training-gpu-process-name" title={process.name}>{process.name}</span>
        <span>{gib(process.memory_mib)} GiB</span>
        <span>{uptime(process.uptime_seconds)}</span>
        <span className="training-gpu-folder" title={process.folder ?? undefined}>{process.folder ??
           `PID ${process.pid}`}</span>
      </li>)}
    </ul>}
  </article>;
}

export default function TrainingGpuPanel({ connection, gpus }: {
  connection: UseQueryResult<TrainingConnection>; gpus: UseQueryResult<GpuStatus>;
}): React.JSX.Element {
  const status = gpus.data;
  return <>
    {connection.error && <Alert type="error" showIcon message={connection.error.message} />}
    {gpus.error && <Alert type="error" showIcon message={formatMessage("Không đọc được GPU: {0}", [String(gpus.error.message)])} />}
    <details className="training-resource-panel" data-testid="training-gpus" aria-busy={gpus.isFetching}>
      <summary data-testid="training-gpus-toggle">
        <span className="training-overview-icon"><CloudServerOutlined aria-hidden="true" /></span>
        <div><h3>{translate("Máy training")}</h3><p>{connection.data ?
          `${connection.data.owner_name}/${connection.data.name} · ${connection.data.template_name}` :
          translate("Đang kết nối workspace…")}</p></div>
        <div className="training-gpu-summary">
          {connection.data && <Tag>{connection.data.latest_build.status}</Tag>}
          {status && <strong data-testid="training-gpu-free">{`${translate("Dùng được")} `}{status.free_count}/{
            status.gpus.length}{` ${translate("card")}`}</strong>}
          {gpus.isPending && !gpus.error && <span role="status">{translate("Đang đọc GPU…")}</span>}
        </div>
      </summary>
      <div className="training-gpu-content">
        {gpus.isPending && !gpus.error && <p role="status">{translate("Đang đọc trạng thái GPU…")}</p>}
        {status && <p className="training-hint">{`${translate("VRAM đã dùng không quá 75% và chưa được Hub giữ chỗ. Cập nhật")} `}{
          new Date(status.collected_at).toLocaleTimeString(intlLocale)}{` ${translate("· mỗi 5 giây.")}`}</p>}
        {status && <div className="training-gpu-list">{status.gpus.map((gpu) => <GpuRow key={gpu.uuid} gpu={gpu}
        />)}</div>}
      </div>
    </details></>;
}
