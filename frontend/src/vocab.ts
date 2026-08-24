// Nhãn hiển thị cho các enum của backend. Giữ ở một chỗ để list page, form đăng
// ký và trang chi tiết không mô tả cùng một trạng thái bằng ba cách khác nhau.
import type { IconName } from "./components/hf/icons";
import type { DatasetStatus, Readiness, SizeBucket } from "./api/types";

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
    label: "Sẵn sàng train",
    hint: "Mọi ảnh đều đã có nhãn",
    color: "#22c55e",
    icon: "trophy",
  },
  {
    key: "partial_labels",
    label: "Thiếu nhãn",
    hint: "Mới gán nhãn được một phần",
    color: "#fb923c",
    icon: "bbox",
  },
  {
    key: "unlabeled",
    label: "Chưa gán nhãn",
    hint: "Có ảnh nhưng chưa có nhãn nào",
    color: "#f87171",
    icon: "image",
  },
  {
    key: "empty",
    label: "Chưa có dữ liệu",
    hint: "Đã đăng ký nhưng chưa upload",
    color: "#94a3b8",
    icon: "folderimg",
  },
];

export const READINESS_BY_KEY = new Map(READINESS.map((item) => [item.key, item]));

/** Vòng đời do người đặt — khác readiness, cái này là chủ ý chứ không suy ra. */
export const DATASET_STATUS: { key: DatasetStatus; label: string }[] = [
  { key: "draft", label: "Nháp" },
  { key: "published", label: "Đã phát hành" },
  { key: "deprecated", label: "Ngừng dùng" },
  { key: "disabled", label: "Đã khoá" },
];

export const SIZE_BUCKETS: SizeBucket[] = ["<1K", "1K-100K", "100K-1M", ">1M"];

export const MODALITIES: { key: string; label: string; icon: IconName; color: string }[] = [
  { key: "image", label: "Image", icon: "image", color: "var(--green)" },
  { key: "text", label: "Text", icon: "text", color: "var(--red)" },
  { key: "audio", label: "Audio", icon: "audio", color: "var(--pink)" },
  { key: "video", label: "Video", icon: "video", color: "var(--violet)" },
  { key: "tabular", label: "Tabular", icon: "table", color: "var(--white)" },
];

export const LICENSES = ["apache-2.0", "mit", "cc-by-4.0", "cc0-1.0", "internal", "other"];

export const LANGUAGES: { key: string; label: string }[] = [
  { key: "vi", label: "Vietnamese" },
  { key: "en", label: "English" },
  { key: "multilingual", label: "Multilingual" },
];

export function toggle<T>(values: T[], value: T): T[] {
  return values.includes(value) ? values.filter((item) => item !== value) : [...values, value];
}

/** Tỉ lệ phủ nhãn, dùng cho thanh tiến độ trên thẻ dataset. */
export function labelCoverage(labeled: number, total: number): number {
  return total === 0 ? 0 : Math.round((labeled / total) * 100);
}
