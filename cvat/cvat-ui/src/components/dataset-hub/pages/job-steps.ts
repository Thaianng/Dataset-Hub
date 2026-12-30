import { translate } from "i18n";

type Step = { stage: string; state: string };

/** One name per step on every page. `partner` tells whose reviewer the job waits for. */
export function jobStepLabel({ stage, state }: Step, partner: boolean): string {
  if (state === "rejected") return translate("Cần sửa");
  if (stage === "acceptance") return translate(state === "completed" ? "Đã nghiệm thu" : "Chờ nghiệm thu");
  if (stage === "validation" || state === "completed") return translate(partner ? "Chờ đối tác duyệt" : "Chờ reviewer");
  return translate("Đang gán nhãn");
}

/** Images in jobs we accepted ourselves; the partner's own approvals are counted per image elsewhere. */
export function acceptedJobImages(jobs: readonly (Step & { images: number })[]): number {
  return jobs.reduce((sum, job) => sum + (job.stage === "acceptance" && job.state === "completed" ? job.images : 0), 0);
}
