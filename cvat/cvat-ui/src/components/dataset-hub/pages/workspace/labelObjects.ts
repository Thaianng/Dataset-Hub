import { formatMessage, translate } from "i18n";
import type { ImageLabels, JsonValue } from "../../api/types";
import type { Region } from "../InferCanvas";

export interface LabelObject {
  key: string;
  identity: string | null;
  category: string;
  task: string;
  bbox: number[] | null;
  polygons: number[][];
  geometry: string;
  data: { [key: string]: JsonValue };
  /** Số hiển thị trên box và trong danh sách (mặc định: thứ tự trong mảng + 1). */
  number?: number;
}

export function isRecord(value: JsonValue): value is { [key: string]: JsonValue } {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function numbers(value: JsonValue): value is number[] {
  return Array.isArray(value) && value.every((item) => typeof item === "number" && Number.isFinite(item));
}

/**
 * Custom CVAT attributes as display rows sorted by name (stored key order differs between label files): checkbox
 * values read as yes/no, empty text as a dash.
 */
export function attributeRows(value: JsonValue | undefined): [string, string][] {
  if (value === undefined || !isRecord(value)) return [];
  return Object.entries(value).sort(([left], [right]) => left.localeCompare(right)).map(([name, item]) => [name, typeof item === "boolean" ? translate(item ? "Có" : "Không") :
    item === null || item === "" ? "—" : typeof item === "string" ? item : JSON.stringify(item)]);
}

export interface AttributeChange { name: string; before: string | null; after: string | null }

/** Attributes whose value differs between two versions of one label, by name. */
export function attributeChanges(before: LabelObject, after: LabelObject): AttributeChange[] {
  const old = new Map(attributeRows(before.data.attributes));
  const now = new Map(attributeRows(after.data.attributes));
  return [...new Set([...old.keys(), ...now.keys()])].filter((name) => old.get(name) !== now.get(name))
    .map((name) => ({ name, before: old.get(name) ?? null, after: now.get(name) ?? null }));
}

/** Record tasks whose JSONL rows labelObjects reads as label objects (other records only show raw data). */
const RECORD_TASKS = ["image-classification", "visual-question-answering", "text-recognition", "image-text-to-text"];

export function comparableLabels(labels: ImageLabels[]): boolean {
  return labels.every((entry) => entry.annotation_format === "coco" ||
    (entry.annotation_format === "jsonl" && RECORD_TASKS.includes(entry.task)));
}

function conversationText(value: JsonValue, annotationId: string): string {
  if (!Array.isArray(value) || value.length < 2) {
    throw new Error(formatMessage("Hội thoại cần ít nhất hai lượt: annotation_set_id={0}.", [String(annotationId)]));
  }
  const roles: Readonly<Record<string, string>> = { system: translate("Hệ thống"), user: translate("Người dùng"), assistant: translate("Trợ lý") };
  return value.map((message, index) => {
    if (!isRecord(message) || typeof message.role !== "string" || !["system", "user",
      "assistant"].includes(message.role) ||
      typeof message.content !== "string" || !message.content.length) {
      throw new Error(formatMessage("Lượt hội thoại {0} cần role (system/user/assistant) và content dạng chuỗi không rỗng: annotation_set_id={1}.", [String(index +
         1), String(annotationId)]));
    }
    return `${roles[message.role]}:\n${message.content}`;
  }).join("\n\n");
}

export function labelObjects(labels: ImageLabels[]): LabelObject[] {
  return labels.flatMap((entry): LabelObject[] => {
    if (!isRecord(entry.label)) return [];
    if (["visual-question-answering", "image-text-to-text"].includes(entry.task) &&
       entry.annotation_format === "jsonl" &&
      ("messages" in entry.label || "conversations" in entry.label)) {
      // Imported datasets store the same role/content turns under conversations.
      const turns = "messages" in entry.label ? entry.label.messages : entry.label.conversations;
      return [{
        key: `${entry.annotation_set_id}-0`,
        identity: null,
        category: translate("Hội thoại"),
        task: entry.task,
        bbox: null,
        polygons: [],
        geometry: translate("Hội thoại · Toàn ảnh"),
        data: { ...entry.label, text: conversationText(turns, entry.annotation_set_id) },
      }];
    }
    if (entry.task === "image-classification" && ["jsonl", "csv"].includes(entry.annotation_format)) {
      const values: JsonValue = entry.annotation_format === "csv" && typeof entry.label.labels === "string" ?
        JSON.parse(entry.label.labels) : entry.label.labels;
      if (!Array.isArray(values) || !values.every((value) => typeof value === "string")) {
        throw new Error(
          translate("Nhãn phân loại phải có mảng labels."));
      }
      // Tag attributes are stored per class: {"attributes": {"invoice": {"language": "vi"}}}.
      const perClass = isRecord(entry.label.attributes) ? entry.label.attributes : {};
      return values.map((category, index) => {
        const attributes = perClass[String(category)];
        return {
          key: `${entry.annotation_set_id}-${index}`,
          identity: null,
          category: String(category),
          task: entry.task,
          bbox: null,
          polygons: [],
          geometry: translate("Lớp · Toàn ảnh"),
          data: { labels: values, ...(attributes !== undefined ? { attributes } : {}) },
        };
      });
    }
    if (entry.task === "visual-question-answering" && entry.annotation_format === "jsonl") {
      if (typeof entry.label.question !== "string" || typeof entry.label.answer !== "string") {
        throw new Error(
          formatMessage("Nhãn VQA cần question/answer hoặc hội thoại messages/conversations: annotation_set_id={0}.", [String(entry.annotation_set_id)]));
      }
      return [{
        key: `${entry.annotation_set_id}-0`,
        identity: null,
        category: entry.label.question,
        task: entry.task,
        bbox: null,
        polygons: [],
        geometry: translate("QA · Toàn ảnh"),
        data: {
          text: entry.label.answer,
          document_annotation: { kind: "qa", key: entry.label.question },
          ...(entry.label.attributes !== undefined ? { attributes: entry.label.attributes } : {}),
        },
      }];
    }
    if (["text-recognition", "image-text-to-text"].includes(entry.task) && entry.annotation_format === "jsonl") {
      if (typeof entry.label.text !== "string") throw new Error(formatMessage("Nhãn {0} phải có nội dung text.", [String(entry.task)]));
      return [{
        key: `${entry.annotation_set_id}-0`,
        identity: null,
        category: entry.task === "text-recognition" ? "OCR" : "Image-to-Text",
        task: entry.task,
        bbox: null,
        polygons: [],
        geometry: translate("Text · Toàn ảnh"),
        data: entry.label,
      }];
    }
    if (!Array.isArray(entry.label.annotations)) return [];
    const pageAnnotations = entry.label.annotations.filter((value) => !isRecord(value) ||
      value.document_scope === undefined || value.document_scope === null);
    return pageAnnotations.map((value, index) => {
      if (!isRecord(value)) throw new Error(translate("Nhãn lưu trữ không hợp lệ: object phải là JSON object."));
      const { bbox } = value;
      if (bbox !== undefined && (!numbers(bbox) ||
         bbox.length !== 4)) throw new Error(translate("Nhãn lưu trữ có bbox không hợp lệ."));
      const polygons = Array.isArray(value.segmentation) ? value.segmentation : [];
      if (!polygons.every((polygon) => numbers(polygon) && polygon.length >= 6 && polygon.length % 2 === 0)) {
        throw new Error(translate("Nhãn lưu trữ có polygon không hợp lệ."));
      }
      const ids = value.cvat_shape_ids ?? value.cvat_tag_ids;
      const field = value.document_annotation;
      const native = Array.isArray(value.cvat_geometry) ? value.cvat_geometry[0] : null;
      const nativeType = native && isRecord(native) && typeof native.type === "string" ? native.type : null;
      return {
        key: `${entry.annotation_set_id}-${index}`,
        identity: numbers(ids) && ids.length > 0 ? `${entry.task}:${value.cvat_tag_ids ? "tag:" :
          ""}${[...ids].sort((a, b) => a - b).join(",")}` : null,
        category: field && isRecord(field) && typeof field.key === "string" ? field.key :
          typeof value.category_name === "string" ? value.category_name : String(value.category_id ?? "Nhãn"),
        geometry: field && isRecord(field) ? `${field.kind === "qa" ? "QA" : "KIE"} · ${bbox ? "Box" :
          "Toàn trang"}` : nativeType ? `${nativeType} (khung bao)` : isRecord(value.segmentation) ?
          translate("Mask (khung bao)") : polygons.length > 0 ? "Polygon" : bbox ? translate("Bounding box") :
            entry.task === "text-recognition" ? translate("Text · Toàn ảnh") : entry.task === "image-classification" ?
              translate("Lớp · Toàn ảnh") : "Nhãn",
        task: entry.task,
        bbox: bbox === undefined ? null : bbox as number[],
        polygons: polygons as number[][],
        data: value,
      };
    });
  });
}

function polygonBounds(polygons: number[][]): number[] | null {
  const xs = polygons.flatMap((polygon) => polygon.filter((_, index) => index % 2 === 0));
  const ys = polygons.flatMap((polygon) => polygon.filter((_, index) => index % 2 === 1));
  if (!xs.length) return null;
  const x = Math.min(...xs);
  const y = Math.min(...ys);
  return [x, y, Math.max(...xs) - x, Math.max(...ys) - y];
}

/**
 * A stored label as the Infer canvas/list draw it: pixel geometry scaled to 0-1000, text or content as the card
 * body.
 */
export function labelRegion(object: LabelObject, width: number, height: number): Region {
  const attributes = attributeRows(object.data.attributes);
  const sx = 1000 / Math.max(1, width);
  const sy = 1000 / Math.max(1, height);
  const clamp = (value: number): number => Math.min(1000, Math.max(0, value));
  const bbox = object.bbox ?? polygonBounds(object.polygons);
  return {
    label: object.category,
    number: object.number,
    bbox_2d: bbox ? [clamp(bbox[0] * sx), clamp(bbox[1] * sy), clamp((bbox[0] + bbox[2]) * sx), clamp((bbox[1] +
       bbox[3]) * sy)] : null,
    polygons: object.polygons.map((polygon) => polygon.map((value, index) => value * (index % 2 ? sy : sx))),
    // A box shows its 0-1000 corners like the Infer page; only whole-image labels keep their wording.
    geometry: bbox ? undefined : object.geometry,
    text: typeof object.data.text === "string" ? object.data.text : typeof object.data.content === "string" ?
      object.data.content : null,
    ...(attributes.length ? { attributes } : {}),
  };
}

function canonical(value: JsonValue): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (isRecord(value)) {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`).join(",")}}`;
  }
  return JSON.stringify(typeof value === "number" ? Math.round(value * 1e6) / 1e6 : value);
}

export function objectContent(object: LabelObject): string {
  const { data } = object;
  return canonical({
    task: object.task,
    category: object.category,
    bbox: object.bbox,
    segmentation: data.segmentation || [],
    iscrowd: data.iscrowd ?? 0,
    ...Object.fromEntries(["keypoints", "num_keypoints", "text", "attributes", "cvat_geometry", "document_annotation", "kie_schema"]
      .filter((key) => key in data).map((key) => [key, data[key]])),
  });
}

export interface LabelChange { kind: "added" | "removed" | "modified"; before: LabelObject | null; after:
   LabelObject | null }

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
    const exact = after.findIndex((item, candidate) => !matched.has(candidate) &&
       objectContent(item) === objectContent(old));
    if (exact !== -1) { pairs.set(index, exact); matched.add(exact); }
  });
  before.forEach((old, index) => {
    if (pairs.has(index)) return;
    const candidates = after.map((item, candidate) => ({ item, candidate })).filter(({ candidate }) => !matched.has(
      candidate));
    const identities = old.identity === null ? [] : candidates.filter(({ item }) => item.identity === old.identity);
    const geometry = candidates.filter(({ item }) => item.task === old.task &&
      canonical(item.bbox) === canonical(old.bbox) && canonical(item.polygons) === canonical(old.polygons) &&
         old.bbox !== null);
    const fields = candidates.filter(({ item }) => item.task === old.task &&
      old.data.document_annotation && item.data.document_annotation &&
      canonical(old.data.document_annotation) === canonical(item.data.document_annotation));
    const recognition = candidates.filter(({ item }) => old.task === "text-recognition" && item.task === old.task &&
       item.category === old.category);
    // A whole-image tag (a class, an answer) is the same label when its class is: its attributes may have changed.
    const tags = candidates.filter(({ item }) => old.bbox === null && !old.polygons.length && item.bbox === null &&
      !item.polygons.length && item.task === old.task && item.category === old.category);
    const same = recognition.length === 1 ? recognition[0] : fields.length === 1 ? fields[0] :
      identities.length === 1 ? identities[0] : geometry.length === 1 ? geometry[0] : tags.length === 1 ? tags[0] :
        null;
    if (same) { pairs.set(index, same.candidate); matched.add(same.candidate); }
  });
  // Imported COCO has no native shape IDs. Pair only a unique mutual best overlap.
  before.forEach((old, index) => {
    if (pairs.has(index)) return;
    const scores = after.map((item, candidate) => ({
      candidate,
      score: matched.has(candidate) ? 0 : overlap(old,
        item),
    }));
    const best = Math.max(0, ...scores.map(({ score }) => score));
    const candidates = scores.filter(({ score }) => score === best && score >= 0.5);
    if (candidates.length !== 1) return;
    const { candidate } = candidates[0];
    const reverse = before.map((item, other) => ({
      other,
      score: pairs.has(other) ? 0 : overlap(item,
        after[candidate]),
    }));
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
    else if (objectContent(old) !== objectContent(after[candidate])) {
      changes.push({
        kind: "modified",
        before: old,
        after: after[candidate],
      });
    }
  });
  after.forEach((item, index) => {
    if (!matched.has(index)) {
      changes.push({
        kind: "added",
        before: null,
        after:
     item,
      });
    }
  });
  return changes;
}
