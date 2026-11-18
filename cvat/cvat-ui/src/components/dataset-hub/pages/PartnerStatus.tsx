import { translate, type Message } from "i18n";
import type { DatasetEngagement, EngagementJob } from "../api/client";

type Tone = "neutral" | "info" | "warning" | "success" | "danger";

function Status({ label, tone }: { label: Message; tone: Tone }): JSX.Element {
  return <span className="partner-status" data-tone={tone}>{translate(label)}</span>;
}

export function EngagementStatus({ item }: { item: DatasetEngagement }): JSX.Element {
  if (item.closed) return <Status label="Đã đóng" tone="neutral" />;
  if (item.released_version) return <Status label="Đã phát hành" tone="success" />;
  if (item.release_error) return <Status label="Chưa phát hành được phiên bản" tone="danger" />;
  if (item.provision?.state === "queued") return <Status label="Đang tạo job" tone="info" />;
  if (item.provision?.state === "failed") return <Status label="Tạo job đã dừng" tone="danger" />;
  if (!item.jobs.length) return <Status label="Chờ chia việc" tone="neutral" />;
  if (item.jobs.every((job) => job.stage === "acceptance" && job.state === "completed")) {
    return <Status label="Đã nghiệm thu · đang tạo phiên bản" tone="info" />;
  }
  if (item.jobs.some((job) => job.stage === "acceptance" && job.state !== "completed")) {
    return <Status label="Chờ nghiệm thu" tone="info" />;
  }
  return <Status label="Đang thực hiện" tone="info" />;
}

export function JobStatus({ job }: { job: EngagementJob }): JSX.Element {
  if (job.state === "completed") return <Status label="Hoàn thành" tone="success" />;
  if (job.state === "rejected") {
    return job.assignee_id === null ? <Status label="Chờ chuyển người" tone="warning" /> : <Status label="Cần sửa" tone="warning" />;
  }
  if (job.stage === "validation") return <Status label="Chờ review" tone="info" />;
  if (job.stage === "acceptance") return <Status label="Chờ nghiệm thu" tone="info" />;
  return <Status label={job.assignee_id === null ? "Chờ phân công" : "Gán nhãn"} tone="neutral" />;
}
