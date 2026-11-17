import { formatMessage } from "i18n";
import type { LabelObject } from "./labelObjects";

// Trường KIE của một trang synthetic: attrs.synthetic.fields là đáp án (JSON lồng nhau),
// attrs.synthetic.schema (tuỳ chọn) là lược đồ dạng kie-result của data-synthetic
// ({fields: [{key, type, description, fields}]}). Thiếu lược đồ thì suy ra từ đáp án.

export type KieType = "string" | "boolean" | "list" | "object" | "table";
export const KIE_TYPES: readonly KieType[] = ["string", "boolean", "list", "object", "table"];

export interface KieField {
  key: string;
  type: KieType;
  description?: string;
  fields?: KieField[];
}

export interface KieNode {
  /** JSON Pointer (RFC 6901) của nút, trùng khoá trong kie_boxes. */
  path: string;
  key: string;
  type: KieType;
  description?: string;
  /** Lá: giá trị đã bóc; nhánh: undefined. */
  value?: unknown;
  /** Lá không có giá trị trên trang (null, "" hoặc danh sách rỗng). */
  empty: boolean;
  children: KieNode[];
  /** Nhánh table ở chế độ giá trị: số hàng. */
  rows?: number;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function escapeToken(token: string): string {
  return token.replace(/~/g, "~0").replace(/\//g, "~1");
}

/** Lược đồ lưu kèm trang, chỉ khi đúng dạng kie-result; sai dạng thì bỏ qua, không hiện lỗi. */
export function storedSchema(value: unknown): KieField[] | null {
  if (!isObject(value) || !Array.isArray(value.fields)) return null;
  const fields = value.fields.map(parseField);
  return fields.every((field): field is KieField => field !== null) ? fields : null;
}

function parseField(value: unknown): KieField | null {
  if (!isObject(value) || typeof value.key !== "string" || !KIE_TYPES.includes(value.type as KieType)) return null;
  const field: KieField = { key: value.key, type: value.type as KieType };
  if (typeof value.description === "string" && value.description) field.description = value.description;
  if (Array.isArray(value.fields)) {
    const children = value.fields.map(parseField);
    if (!children.every((child): child is KieField => child !== null)) return null;
    field.fields = children;
  }
  return field;
}

function inferType(value: unknown): KieType {
  if (typeof value === "boolean") return "boolean";
  if (Array.isArray(value)) return value.length > 0 && value.every(isObject) ? "table" : "list";
  if (isObject(value)) return "object";
  return "string";
}

/** Lược đồ suy ra từ đáp án: bảng gộp cột của mọi hàng, kiểu lấy từ giá trị đầu tiên khác null. */
export function inferSchema(value: unknown): KieField[] {
  if (!isObject(value)) return [];
  return Object.entries(value).map(([key, child]) => inferField(key, [child]));
}

function inferField(key: string, samples: unknown[]): KieField {
  const present = samples.filter((sample) => sample !== null && sample !== undefined && sample !== "");
  const type = inferType(present[0]);
  if (type === "object") return { key, type, fields: mergeFields(present.filter(isObject)) };
  if (type === "table") {
    return {
      key,
      type,
      fields: mergeFields(present.flatMap((rows) => (rows as unknown[]).filter(isObject))),
    };
  }
  return { key, type };
}

function mergeFields(rows: Record<string, unknown>[]): KieField[] {
  const keys = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return keys.map((key) => inferField(key, rows.filter((row) => key in row).map((row) => row[key])));
}

export function fieldAt(fields: KieField[] | undefined, key: string): KieField | undefined {
  return fields?.find((field) => field.key === key);
}

function emptyValue(value: unknown): boolean {
  return value === null || value === undefined || value === "" || (Array.isArray(value) && value.length === 0);
}

/** Cây giá trị: mỗi khoá của đáp án một nút, bảng mở thành các hàng, kiểu và mô tả tra theo lược đồ. */
export function valueTree(value: unknown, schema: KieField[]): KieNode[] {
  if (!isObject(value)) return [];
  return Object.entries(value).map(([key, child]) => valueNode(key, child, fieldAt(schema, key), `/${escapeToken(
    key)}`));
}

function valueNode(key: string, value: unknown, field: KieField | undefined, path: string): KieNode {
  const type = field?.type ?? inferType(value);
  const base = {
    path, key, type, description: field?.description,
  };
  if (type === "object" && isObject(value)) {
    return {
      ...base,
      empty: false,
      children: Object.entries(value).map(([childKey, child]) => valueNode(childKey, child, fieldAt(field?.fields,
        childKey), `${path}/${escapeToken(childKey)}`)),
    };
  }
  if (type === "table" && Array.isArray(value)) {
    const rows = value.map((row, index) => ({
      path: `${path}/${index}`,
      key: formatMessage("Hàng {0}", [String(index + 1)]),
      type: "object" as const,
      empty: false,
      children: isObject(row) ? Object.entries(row).map(([childKey, child]) => valueNode(childKey, child, fieldAt(
        field?.fields, childKey), `${path}/${index}/${escapeToken(childKey)}`)) : [],
    }));
    return {
      ...base, empty: rows.length === 0, rows: rows.length, children: rows,
    };
  }
  if (type === "list" && Array.isArray(value)) {
    return {
      ...base,
      empty: value.length === 0,
      rows: value.length,
      children: value.map((item, index) => ({
        path: `${path}/${index}`,
        key: String(index + 1),
        type: "string",
        value: item,
        empty: emptyValue(item),
        children: [],
      })),
    };
  }
  return {
    ...base, value, empty: emptyValue(value), children: [],
  };
}

/** Cây lược đồ: khoá, kiểu và mô tả; bảng chỉ hiện các cột, không có giá trị. */
export function schemaTree(schema: KieField[], parent = ""): KieNode[] {
  return schema.map((field) => {
    const path = `${parent}/${escapeToken(field.key)}`;
    return {
      path,
      key: field.key,
      type: field.type,
      description: field.description,
      empty: false,
      children: field.fields ? schemaTree(field.fields, path) : [],
    };
  });
}

export function leaves(nodes: KieNode[]): KieNode[] {
  return nodes.flatMap((node) => (node.children.length > 0 || node.type === "object" || node.type === "table" ?
    leaves(node.children) : [node]));
}

export function branches(nodes: KieNode[]): string[] {
  return nodes.flatMap((node) => (node.children.length > 0 ? [node.path, ...branches(node.children)] : []));
}

/** Số trường lá của một đáp án, cho nhãn tab khi chưa dựng cây. */
export function kieLeafCount(fields: unknown): number {
  return leaves(valueTree(fields, [])).length;
}

/** Vị trí trường trên trang (attrs.synthetic.kie_boxes): JSON Pointer -> các box x0 y0 x1 y1 theo 0-1000. */
export type KieBoxes = Record<string, number[][]>;

export function kieBoxes(value: unknown): KieBoxes | null {
  if (!isObject(value)) return null;
  const boxes: KieBoxes = {};
  for (const [pointer, list] of Object.entries(value)) {
    if (!Array.isArray(list)) continue;
    const valid = list.filter((box): box is number[] => Array.isArray(box) && box.length === 4 && box.every((n) => typeof n === "number" && Number.isFinite(n)));
    if (valid.length > 0) boxes[pointer] = valid;
  }
  return Object.keys(boxes).length > 0 ? boxes : null;
}

export function kieBoxKey(pointer: string, index: number): string {
  return `kie:${index}:${pointer}`;
}

/** Con trỏ JSON của một box KIE trên canvas (ngược với kieBoxKey). */
export function kiePointer(key: string): string {
  return key.replace(/^kie:\d+:/, "");
}

/** Số thứ tự của từng trường lá (1..n theo thứ tự cây giá trị): hiện trong cây và trên box cùng trường. */
export function leafNumbers(fields: unknown, schema?: unknown): Map<string, number> {
  const list = leaves(valueTree(fields, storedSchema(schema) ?? inferSchema(fields)));
  return new Map(list.map((node, index) => [node.path, index + 1]));
}

/**
 * Các box KIE của trang như nhãn trên canvas: bbox pixel [x, y, w, h], tên trường làm nhãn, giá trị làm nội
 * dung, số trùng với cây.
 */
export function kieBoxObjects(boxes: KieBoxes, fields: unknown, width: number, height: number, schema?: unknown):
LabelObject[] {
  const values = new Map(leaves(valueTree(fields, storedSchema(schema) ?? inferSchema(fields))).map((node) => [
    node.path, node]));
  const numbers = leafNumbers(fields, schema);
  const sx = width / 1000;
  const sy = height / 1000;
  const objects = Object.entries(boxes).flatMap(([pointer, list]) => list.map((box, index): LabelObject => {
    const node = values.get(pointer);
    const text = node?.value === undefined || node.value === null ? "" : String(node.value);
    return {
      key: kieBoxKey(pointer, index),
      identity: null,
      task: "kie",
      geometry: "KIE",
      number: numbers.get(pointer),
      category: node?.key ?? pointer.split("/").pop()?.replace(/~1/g, "/").replace(/~0/g, "~") ?? pointer,
      bbox: [box[0] * sx, box[1] * sy, (box[2] - box[0]) * sx, (box[3] - box[1]) * sy],
      polygons: [],
      data: { text, kie_pointer: pointer },
    };
  }));
  return objects.sort((a, b) => (a.number ?? Infinity) - (b.number ?? Infinity));
}

/**
 * Nhãn KIE dạng COCO (document_annotation kind "kie", mỗi nhãn một khoá toàn trang) gộp thành đáp án {khoá: giá
 * trị}; khoá lặp thành danh sách.
 */
export function isKieLabel(object: LabelObject): boolean {
  return object.geometry.startsWith("KIE");
}

export function fieldsFromLabels(objects: LabelObject[]): Record<string, unknown> {
  const fields: Record<string, unknown> = {};
  for (const object of objects) {
    const text = typeof object.data.text === "string" ? object.data.text : "";
    const current = fields[object.category];
    fields[object.category] = current === undefined ? text : Array.isArray(current) ? [...current, text] : [current,
      text];
  }
  return fields;
}

/**
 * Nhãn KIE dạng COCO có vị trí: đổi khoá sang kie:<i>:<con trỏ> (như kieBoxObjects) để cây trường nối được với
 * box trên canvas.
 */
export function kieLabelObjects(objects: LabelObject[], fields: unknown): LabelObject[] {
  const numbers = leafNumbers(fields);
  const counts = new Map<string, number>();
  for (const object of objects) counts.set(object.category, (counts.get(object.category) ?? 0) + 1);
  const seen = new Map<string, number>();
  return objects.flatMap((object) => {
    const index = seen.get(object.category) ?? 0;
    seen.set(object.category, index + 1);
    if (object.bbox === null && object.polygons.length === 0) return [];
    const base = `/${escapeToken(object.category)}`;
    const pointer = (counts.get(object.category) ?? 0) > 1 ? `${base}/${index}` : base;
    return [{
      ...object,
      key: kieBoxKey(pointer, 0),
      number: numbers.get(pointer),
      data: {
        ...object.data,
        kie_pointer:
         pointer,
      },
    }];
  }).sort((a, b) => (a.number ?? Infinity) - (b.number ?? Infinity));
}
