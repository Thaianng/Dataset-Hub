// Nhãn hiển thị cho các enum của backend. Giữ ở một chỗ để list page, form đăng
// ký và trang chi tiết không mô tả cùng một trạng thái bằng ba cách khác nhau.
import { translate } from "i18n";
import type { IconName } from "./components/hf/icons";
import type {
  DatasetStatus, Gated, Readiness, SizeBucket, Visibility,
} from "./api/types";

/** Bậc thang readiness — backend suy ra từ dữ liệu thật, người dùng không đặt được. */
export const READINESS: {
  key: Readiness;
  label: string;
  hint: string;
  color: string;
  icon: IconName;
}[] = [
  {
    key: "ready",
    label: translate("Đủ nhãn"),
    hint: translate("Mọi ảnh đều đã có nhãn"),
    color: "#166534",
    icon: "trophy",
  },
  {
    key: "partial_labels",
    label: translate("Thiếu nhãn"),
    hint: translate("Mới gán nhãn được một phần"),
    color: "#92400E",
    icon: "bbox",
  },
  {
    key: "unlabeled",
    label: translate("Chưa gán nhãn"),
    hint: translate("Có ảnh nhưng chưa có nhãn nào"),
    color: "#B91C1C",
    icon: "image",
  },
  {
    key: "empty",
    label: translate("Chưa có dữ liệu"),
    hint: translate("Đã đăng ký nhưng chưa upload"),
    color: "#566373",
    icon: "folderimg",
  },
];

export const READINESS_BY_KEY = new Map(READINESS.map((item) => [item.key, item]));

export const VISIBILITY: { key: Visibility; label: string }[] = [
  { key: "public", label: translate("public") },
  { key: "internal", label: translate("internal") },
  { key: "private", label: translate("private") },
  { key: "restricted", label: translate("restricted (hạn chế)") },
  { key: "confidential", label: translate("confidential (mật)") },
];

/** Chỉ 2 mức nhạy cảm cao (restricted/confidential) mới cần cảnh báo nổi bật
 * trên UI — private/internal/public hiển thị thẳng bằng tên, không cần badge. */
export const SENSITIVE_VISIBILITY: {
  key: Visibility;
  label: string;
  hint: string;
  color: string;
  icon: IconName;
}[] = [
  {
    key: "confidential",
    label: translate("Mật"),
    hint: translate("Dữ liệu mật — hạn chế tối đa người truy cập"),
    color: "#9F1239",
    icon: "lock",
  },
  {
    key: "restricted",
    label: translate("Hạn chế"),
    hint: translate("Dữ liệu hạn chế — chỉ chia sẻ khi cần thiết"),
    color: "#92400E",
    icon: "lock",
  },
];

export const SENSITIVE_VISIBILITY_BY_KEY = new Map(
  SENSITIVE_VISIBILITY.map((item) => [item.key, item]),
);

/** SYN-01: dataset toàn bộ/một phần do model sinh ra phải tự khai báo — badge
 * cảnh báo để người dùng không nhầm với dữ liệu thu thập thật. */
export const SYNTHETIC_BADGE = {
  label: translate("Synthetic"),
  hint: translate("Dữ liệu tổng hợp — toàn bộ hoặc một phần do model sinh ra, không phải thu thập thật"),
  color: "#6D28D9",
  icon: "spark" as IconName,
};

/** Vòng đời do người đặt — khác readiness, cái này là chủ ý chứ không suy ra. */
export const DATASET_STATUS: { key: DatasetStatus; label: string }[] = [
  { key: "draft", label: translate("Nháp") },
  { key: "published", label: translate("Đã phát hành") },
  { key: "deprecated", label: translate("Ngừng dùng") },
  { key: "disabled", label: translate("Đã khoá") },
];

export const DATASET_STATUS_BY_KEY = new Map(DATASET_STATUS.map((item) => [item.key, item]));

/** Mức kiểm soát truy cập. Nhãn tiếng Việt vì đây là khái niệm quy trình,
 * khác VISIBILITY ở trên — visibility giữ nguyên tên tiếng Anh vì đó là
 * thuật ngữ chuẩn mà cả team lẫn tài liệu API đều dùng. */
export const GATED: { key: Gated; label: string; hint: string }[] = [
  { key: "none", label: translate("Mở"), hint: translate("Ai có quyền xem dataset là tải được ngay") },
  { key: "auto", label: translate("Tự động duyệt"), hint: translate("Yêu cầu truy cập được duyệt tự động") },
  { key: "manual", label: translate("Duyệt tay"), hint: translate("Chủ sở hữu phải duyệt từng yêu cầu truy cập") },
];

export const GATED_BY_KEY = new Map(GATED.map((item) => [item.key, item]));

export const SIZE_BUCKETS: SizeBucket[] = ["<1K", "1K-100K", "100K-1M", ">1M"];

export const MODALITIES: { key: string; label: string; icon: IconName; color: string }[] = [
  {
    key: "image", label: translate("Image"), icon: "image", color: "var(--green)",
  },
  {
    key: "text", label: translate("Text"), icon: "text", color: "var(--red)",
  },
  {
    key: "audio", label: translate("Audio"), icon: "audio", color: "var(--pink)",
  },
  {
    key: "video", label: translate("Video"), icon: "video", color: "var(--violet)",
  },
  {
    key: "tabular", label: translate("Tabular"), icon: "table", color: "var(--white)",
  },
];

export const LICENSES = ["apache-2.0", "mit", "cc-by-4.0", "cc0-1.0", "internal", "other"];

export const LANGUAGES: { key: string; label: string }[] = [
  { key: "vi", label: translate("Vietnamese") },
  { key: "en", label: translate("English") },
  { key: "multilingual", label: translate("Multilingual") },
];

export function toggle<T>(values: T[], value: T): T[] {
  return values.includes(value) ? values.filter((item) => item !== value) : [...values, value];
}

/** Tỉ lệ phủ nhãn, dùng cho thanh tiến độ trên thẻ dataset. */
export function labelCoverage(labeled: number, total: number): number {
  return total === 0 ? 0 : Math.round((labeled / total) * 100);
}
