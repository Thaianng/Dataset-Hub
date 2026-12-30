import { formatMessage, translate } from "i18n";
import type { EngagementJob } from "../api/client";

/** A batch waits for acceptance only when no job is still with the partner; until then it says how many wait. */
export function openEngagementLabel(jobs: readonly Pick<EngagementJob, "stage" | "state">[]): string {
  const waiting = jobs.filter((job) => job.stage === "acceptance" && job.state !== "completed").length;
  if (!waiting) return translate("Đang thực hiện");
  if (jobs.every((job) => job.stage === "acceptance")) return translate("Chờ nghiệm thu");
  return formatMessage("Đang thực hiện · {0} job chờ nghiệm thu", [String(waiting)]);
}
