/* Ánh xạ enum backend -> tone của Badge. Tách khỏi badge.tsx để file kia
   chỉ export component (điều kiện để Fast Refresh hoạt động).
   Đây là nguồn sự thật cho màu trạng thái toàn app: trước kia
   .badge-frozen và .pill mỗi nơi tự chọn màu, nên cùng một trạng thái
   hiện ra hai kiểu ở hai màn khác nhau. */
import type { BadgeTone } from "./badge";

export const DATASET_STATUS_TONE: Record<string, BadgeTone> = {
  draft: "neutral",
  published: "success",
  deprecated: "warning",
  disabled: "danger",
};

export const READINESS_TONE: Record<string, BadgeTone> = {
  ready: "success",
  partial_labels: "warning",
  unlabeled: "danger",
  empty: "neutral",
};

export const JOB_STATUS_TONE: Record<string, BadgeTone> = {
  pending: "neutral",
  listing: "info",
  running: "info",
  merging: "info",
  scanning: "info",
  done: "success",
  ready: "success",
  approved: "success",
  accepted: "success",
  failed: "danger",
  rejected: "danger",
  cancelled: "neutral",
};

export const VISIBILITY_TONE: Record<string, BadgeTone> = {
  public: "success",
  internal: "info",
  private: "neutral",
  restricted: "warning",
  confidential: "danger",
};
