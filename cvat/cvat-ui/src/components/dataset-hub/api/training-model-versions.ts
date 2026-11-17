import { intlLocale } from "i18n/language";

export const IDP_PLAYGROUND_URL = "https://p9334-4qfplts7teust4qaen6cb7inho.apps.uavx.vts-ai.space";

export type TrainingSnapshot = {
  samples: number | null;
  layout_boxes: number | null;
  datasets: Record<string, number> | null;
};
export type DlaEvaluation = {
  warning: string | null;
  suites: Array<{ key: string; name: string; pages: number; noise: boolean; metrics: Record<string, number | null> }>;
};
export type ModelVersion = {
  version_id: string;
  model_name: string;
  task: "dla" | "kie";
  status: string;
  created: string;
  training: { epochs: number; steps: number; eval_loss: number | null };
  data: { train: TrainingSnapshot; validation: TrainingSnapshot };
  evaluation: DlaEvaluation | null;
};
export type KieScores = {
  em: number | null;
  anls: number | null;
  doc_all: number | null;
  em_norm: number | null;
  em_filled: number | null;
  halluc: number | null;
  em_macro: number | null;
  json_ok: number | null;
};
export type KieDataset = { documents: number; fields: number; metrics: KieScores };
export type KieRun = {
  run: string;
  label: string;
  version_id: string | null;
  baseline: boolean;
  evaluated_at: string;
  suites: Record<string, KieDataset & { name: string }>;
  datasets: Record<string, KieDataset>;
};
export type KieDelta = { delta: number; ci95: [number, number] };
export type KieBenchmark = {
  bench: { documents: number };
  runs: KieRun[];
  deltas: Record<string, Record<string, KieDelta>>;
};
export type ModelVersionCatalog = { versions: ModelVersion[]; kie_bench: KieBenchmark };

export function formatModelMetric(value: number | null | undefined, digits: number): string {
  return value == null ? "—" : value.toLocaleString(intlLocale, {
    minimumFractionDigits: digits, maximumFractionDigits: digits,
  });
}
