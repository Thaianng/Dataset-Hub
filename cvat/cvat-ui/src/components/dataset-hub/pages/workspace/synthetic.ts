import type { AliasItem } from "../../api/types";

// Dữ liệu synthetic được nạp bởi dataset_hub_tools/push_synthetic.py:
// tóm tắt dataset ở metadata.synthetic, thông tin từng trang ở attrs.synthetic.

export interface SyntheticForm {
  form: string;
  truth: string;
  samples: number;
  pages: number;
  boxes: number;
  profiles: string[];
  content_score?: number;
  teds_s?: number;
}

export interface SyntheticSummary {
  source: string;
  name: string;
  gitSha?: string;
  startedAt?: string;
  finishedAt?: string;
  labelProfile?: string;
  totals: { documents?: number; pages?: number; boxes?: number };
  labels: Record<string, number>;
  hardness?: { model?: string; content_score?: number; teds_s?: number; bbox_f1_at_75?: number; table_score?: number };
  filters: { forms: string[]; degradations: string[]; characteristics: string[]; profiles: string[] };
  forms: SyntheticForm[];
}

export interface SyntheticPage {
  dataset: string;
  form: string;
  sample: string;
  page: number;
  pages: number;
  truth: string;
  profile?: string;
  characteristics: string[];
  exhibits: string[];
  degradations: string[];
  warp: boolean;
  degradation_ops?: Record<string, unknown>;
  skipped: boolean;
  augraphy_profile?: string;
  blocks?: { name: string; type: string }[];
  fields?: unknown;
  /** Lược đồ dạng kie-result ({fields: [{key, type, description, fields}]}), chỉ ở trang đầu như fields. */
  schema?: unknown;
  /** Vị trí trường trên trang này: JSON Pointer -> [[x0, y0, x1, y1], …] theo 0-1000. */
  kie_boxes?: unknown;
}

export interface SyntheticFilters {
  form: string;
  degradation: string;
  profile: string;
  characteristic: string;
}

export const NO_SYNTHETIC_FILTERS: SyntheticFilters = {
  form: "", degradation: "", profile: "", characteristic: "",
};

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function syntheticSummary(metadata: Record<string, unknown>): SyntheticSummary | null {
  const value = metadata.synthetic;
  return isObject(value) && Array.isArray(value.forms) && isObject(value.filters) ?
    value as unknown as SyntheticSummary : null;
}

export function pageSynthetic(item: AliasItem): SyntheticPage | null {
  const value = item.attrs.synthetic;
  return isObject(value) && typeof value.form === "string" ? value as unknown as SyntheticPage : null;
}

// attrs_contains dùng JSONB @>: mảng khớp khi chứa phần tử, nên một giá trị
// degradation/characteristic là đủ.
export function syntheticAttrs(filters: SyntheticFilters): Record<string, unknown> | null {
  const synthetic: Record<string, unknown> = {};
  if (filters.form) synthetic.form = filters.form;
  if (filters.profile) synthetic.profile = filters.profile;
  if (filters.degradation) synthetic.degradations = [filters.degradation];
  if (filters.characteristic) synthetic.characteristics = [filters.characteristic];
  return Object.keys(synthetic).length > 0 ? { synthetic } : null;
}
