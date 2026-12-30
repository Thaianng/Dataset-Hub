import { formatMessage, translate, type Message } from "i18n";
import type { EngagementJob } from "../api/client";
import { jobStep } from "./job-steps";

type BatchJob = Pick<EngagementJob, "stage" | "state" | "accepting">;

/**
 * The stage of a whole batch is the earliest step any of its jobs is still in. Jobs may be handed over one by one,
 * so an earlier stage also says how many already wait for acceptance.
 */
export function openEngagementLabel(jobs: readonly BatchJob[]): string {
  const steps = new Set(jobs.map(jobStep));
  const waiting = jobs.filter((job) => jobStep(job) === "acceptance");
  let stage: Message | null = null;
  if (steps.has("annotating")) stage = "Đang gán nhãn";
  else if (steps.has("review")) stage = "Chờ đối tác duyệt";
  else if (steps.has("rework")) stage = "Đối tác đang sửa";
  if (stage) {
    return waiting.length ? formatMessage("{0} · {1} chờ nghiệm thu", [translate(stage), String(waiting.length)]) :
      translate(stage);
  }
  const started = steps.has("accepted") || waiting.some((job) => job.accepting || job.state !== "new");
  return started ? formatMessage("Đang nghiệm thu · còn {0}", [String(waiting.length)]) : translate("Chờ nghiệm thu");
}
