import { translate, type Message } from "i18n";
import type { DatasetEngagement, EngagementJob } from "../api/client";
import { openEngagementLabel } from "./engagement-progress";
import { jobStepLabel } from "./job-steps";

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
  return <span className="partner-status" data-tone="info">{openEngagementLabel(item.jobs)}</span>;
}

export function JobStatus({ job }: { job: EngagementJob }): JSX.Element {
  if (job.assignee_id === null && job.state === "rejected") return <Status label="Chờ chuyển người" tone="warning" />;
  if (job.assignee_id === null && job.stage === "annotation") return <Status label="Chờ phân công" tone="neutral" />;
  let tone: Tone = "info";
  if (job.state === "rejected") tone = "warning";
  else if (job.stage === "annotation") tone = "neutral";
  else if (job.stage === "acceptance" && job.state === "completed") tone = "success";
  return <span className="partner-status" data-tone={tone}>{jobStepLabel(job, true)}</span>;
}
