import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { Tag } from "antd";
import { DatabaseOutlined } from "@ant-design/icons";
import type { IvpCluster } from "../api/client";

export type GpuAvailability = { type: string; profile: string; total: number; used: number | null; free: number |
   null };

export function clusterGpus(cluster: IvpCluster): GpuAvailability[] {
  if (!cluster.total_resources) return [];
  return Object.entries(cluster.total_resources.gpuDetail).flatMap(([type, profiles]) => Object.entries(
    profiles).map(([profile, total]) => {
    const used = cluster.used_resources?.gpuDetail[type]?.[profile] ?? null;
    return {
      type, profile, total, used, free: used === null ? null : Math.max(0, total - used),
    };
  }));
}

export function gpuProfileLabel(profile: string): string {
  return profile === "nvidia.com/gpu" ? translate("Nguyên card") : profile.replace("nvidia.com/mig-", "MIG ");
}

export default function IvpResources({ clusters }: { clusters: IvpCluster[] }): React.JSX.Element {
  return <div className="ivp-resource-grid" data-testid="ivp-resources">
    {clusters.map((cluster) => <article className="ivp-cluster-card" key={cluster.id} data-testid={
      `ivp-cluster-${cluster.id}`}>
      <div className="ivp-cluster-heading"><DatabaseOutlined aria-hidden="true" /><h3>{cluster.name}</h3>
        <Tag color={cluster.is_active ? "success" : "default"}>{cluster.is_active ? "Hoạt động" : translate("Không hoạt động")}
        </Tag></div>
      {cluster.total_resources && cluster.used_resources ? <dl className="ivp-cluster-stats">
        <div><dt>{translate("CPU đang dùng / tổng")}</dt><dd>{cluster.used_resources.cpu.toLocaleString(intlLocale, { maximumFractionDigits: 1 })} / {
          cluster.total_resources.cpu.toLocaleString(intlLocale)} <small>{translate("core")}</small></dd></div>
        <div><dt>{translate("RAM đang dùng / tổng")}</dt><dd>{(cluster.used_resources.memory / 1024).toLocaleString(intlLocale, { maximumFractionDigits: 1 })} / {(cluster.total_resources.memory / 1024).toLocaleString(intlLocale, { maximumFractionDigits: 1 })} <small>GiB</small></dd></div>
      </dl> : <p role="status">{translate("IVP chưa cung cấp số liệu tài nguyên cho cụm này.")}</p>}
      {clusterGpus(cluster).filter((gpu) => gpu.total > 0).map((gpu) => <div className="ivp-gpu-resource" key={
        `${gpu.type}/${gpu.profile}`}
      data-full={gpu.free === 0} data-testid={`ivp-gpu-${cluster.id}-${gpu.type}-${gpu.profile}`}>
        <strong>{gpuProfileLabel(gpu.profile)} <small>{gpu.type.replace("NVIDIA_", "NVIDIA ")}</small></strong>
        <span>{gpu.free === null ? translate("Chưa có số liệu sử dụng") :
          formatMessage("{0}/{1} trống · {2} đang dùng", [String(gpu.free), String(gpu.total), String(gpu.used)])}</span>
        {gpu.total > 0 && gpu.used !== null && <progress max={gpu.total} value={gpu.used} aria-label={
          formatMessage("{0} {1} đang dùng", [String(gpu.type), String(gpuProfileLabel(gpu.profile))])} />}
      </div>)}
    </article>)}
  </div>;
}
