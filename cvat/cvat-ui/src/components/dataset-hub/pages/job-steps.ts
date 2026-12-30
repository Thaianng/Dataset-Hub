import { translate } from "i18n";

type Step = { stage: string; state: string };
export type JobStep = "annotating" | "rework" | "review" | "acceptance" | "accepted";

const names = {
  annotating: "Đang gán nhãn", rework: "Cần sửa", acceptance: "Chờ nghiệm thu", accepted: "Đã nghiệm thu",
} as const;

export function jobStep({ stage, state }: Step): JobStep {
  if (state === "rejected") return "rework";
  if (stage === "acceptance") return state === "completed" ? "accepted" : "acceptance";
  return stage === "validation" || state === "completed" ? "review" : "annotating";
}

export function stepName(step: JobStep, partner: boolean): string {
  if (step === "review") return translate(partner ? "Chờ đối tác duyệt" : "Chờ reviewer");
  return translate(names[step]);
}

/** One name per step on every page. `partner` tells whose reviewer the job waits for. */
export function jobStepLabel(job: Step, partner: boolean): string {
  return stepName(jobStep(job), partner);
}

/** Images in jobs we accepted ourselves; the partner's own approvals are counted per image elsewhere. */
export function acceptedJobImages(jobs: readonly (Step & { images: number })[]): number {
  return jobs.reduce((sum, job) => sum + (job.stage === "acceptance" && job.state === "completed" ? job.images : 0), 0);
}
