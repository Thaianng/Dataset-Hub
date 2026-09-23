import type { ImageLabels, JsonValue } from "../../api/types";

export interface LabelObject {
  key: string;
  identity: string | null;
  category: string;
  task: string;
  bbox: number[] | null;
  polygons: number[][];
  geometry: string;
  data: { [key: string]: JsonValue };
}

export function isRecord(value: JsonValue): value is { [key: string]: JsonValue } {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function numbers(value: JsonValue): value is number[] {
  return Array.isArray(value) && value.every((item) => typeof item === "number" && Number.isFinite(item));
}

export function labelObjects(labels: ImageLabels[]): LabelObject[] {
  return labels.flatMap((entry) => {
    if (!isRecord(entry.label) || !Array.isArray(entry.label.annotations)) return [];
    return entry.label.annotations.map((value, index) => {
      if (!isRecord(value)) throw new Error("Nhãn lưu trữ không hợp lệ: object phải là JSON object.");
      const bbox = value.bbox;
      if (bbox !== undefined && (!numbers(bbox) || bbox.length !== 4)) throw new Error("Nhãn lưu trữ có bbox không hợp lệ.");
      const polygons = Array.isArray(value.segmentation) ? value.segmentation : [];
      if (!polygons.every((polygon) => numbers(polygon) && polygon.length >= 6 && polygon.length % 2 === 0)) {
        throw new Error("Nhãn lưu trữ có polygon không hợp lệ.");
      }
      const ids = value.cvat_shape_ids ?? value.cvat_tag_ids;
      const field = value.document_annotation;
      const native = Array.isArray(value.cvat_geometry) ? value.cvat_geometry[0] : null;
      const nativeType = native && isRecord(native) && typeof native.type === "string" ? native.type : null;
      return {
        key: `${entry.annotation_set_id}-${index}`,
        identity: numbers(ids) && ids.length > 0 ? `${entry.task}:${value.cvat_tag_ids ? "tag:" : ""}${[...ids].sort((a, b) => a - b).join(",")}` : null,
        category: field && isRecord(field) && typeof field.key === "string" ? field.key : typeof value.category_name === "string" ? value.category_name : String(value.category_id ?? "Nhãn"),
        geometry: field && isRecord(field) ? `${field.kind === "qa" ? "QA" : "KIE"} · Toàn trang` : nativeType ? `${nativeType} (khung bao)` : isRecord(value.segmentation) ? "Mask (khung bao)" : polygons.length > 0 ? "Polygon" : bbox ? "Bounding box" : "Nhãn",
        task: entry.task, bbox: bbox === undefined ? null : bbox as number[], polygons: polygons as number[][], data: value,
      };
    });
  });
}

function canonical(value: JsonValue): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (isRecord(value)) return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`).join(",")}}`;
  return JSON.stringify(typeof value === "number" ? Math.round(value * 1e6) / 1e6 : value);
}

export function objectContent(object: LabelObject): string {
  const data = object.data;
  return canonical({ task: object.task, category: object.category, bbox: object.bbox,
    segmentation: data.segmentation || [], iscrowd: data.iscrowd ?? 0,
    ...Object.fromEntries(["keypoints", "num_keypoints", "text", "attributes", "cvat_geometry", "document_annotation"]
      .filter((key) => key in data).map((key) => [key, data[key]])),
  });
}

export interface LabelChange { kind: "added" | "removed" | "modified"; before: LabelObject | null; after: LabelObject | null }

function overlap(before: LabelObject, after: LabelObject): number {
  if (before.task !== after.task || before.category !== after.category || !before.bbox || !after.bbox) return 0;
  const [x, y, width, height] = before.bbox;
  const [otherX, otherY, otherWidth, otherHeight] = after.bbox;
  const intersection = Math.max(0, Math.min(x + width, otherX + otherWidth) - Math.max(x, otherX)) *
    Math.max(0, Math.min(y + height, otherY + otherHeight) - Math.max(y, otherY));
  const union = width * height + otherWidth * otherHeight - intersection;
  return union > 0 ? intersection / union : 0;
}

export function compareLabels(before: LabelObject[], after: LabelObject[]): LabelChange[] {
  const pairs = new Map<number, number>();
  const matched = new Set<number>();
  // Reserve every exact match before pairing edits, so an edit cannot steal an unchanged object.
  before.forEach((old, index) => {
    const exact = after.findIndex((item, candidate) => !matched.has(candidate) && objectContent(item) === objectContent(old));
    if (exact !== -1) { pairs.set(index, exact); matched.add(exact); }
  });
  before.forEach((old, index) => {
    if (pairs.has(index)) return;
    const candidates = after.map((item, candidate) => ({ item, candidate })).filter(({ candidate }) => !matched.has(candidate));
    const identities = old.identity === null ? [] : candidates.filter(({ item }) => item.identity === old.identity);
    const geometry = candidates.filter(({ item }) => item.task === old.task &&
      canonical(item.bbox) === canonical(old.bbox) && canonical(item.polygons) === canonical(old.polygons) && old.bbox !== null);
    const fields = candidates.filter(({ item }) => item.task === old.task &&
      old.data.document_annotation && item.data.document_annotation &&
      canonical(old.data.document_annotation) === canonical(item.data.document_annotation));
    const same = fields.length === 1 ? fields[0] : identities.length === 1 ? identities[0] : geometry.length === 1 ? geometry[0] : null;
    if (same) { pairs.set(index, same.candidate); matched.add(same.candidate); }
  });
  // Imported COCO has no native shape IDs. Pair only a unique mutual best overlap.
  before.forEach((old, index) => {
    if (pairs.has(index)) return;
    const scores = after.map((item, candidate) => ({ candidate, score: matched.has(candidate) ? 0 : overlap(old, item) }));
    const best = Math.max(0, ...scores.map(({ score }) => score));
    const candidates = scores.filter(({ score }) => score === best && score >= 0.5);
    if (candidates.length !== 1) return;
    const candidate = candidates[0].candidate;
    const reverse = before.map((item, other) => ({ other, score: pairs.has(other) ? 0 : overlap(item, after[candidate]) }));
    const reverseBest = Math.max(...reverse.map(({ score }) => score));
    const reverseMatches = reverse.filter(({ score }) => score === reverseBest);
    if (reverseMatches.length === 1 && reverseMatches[0].other === index) {
      pairs.set(index, candidate); matched.add(candidate);
    }
  });
  const changes: LabelChange[] = [];
  before.forEach((old, index) => {
    const candidate = pairs.get(index);
    if (candidate === undefined) changes.push({ kind: "removed", before: old, after: null });
    else if (objectContent(old) !== objectContent(after[candidate])) changes.push({ kind: "modified", before: old, after: after[candidate] });
  });
  after.forEach((item, index) => { if (!matched.has(index)) changes.push({ kind: "added", before: null, after: item }); });
  return changes;
}
