// Compare a CVAT job frame with the labels it was handed to the annotator with.
// Pure functions: the panel feeds them objects already reduced to label names and attribute names.

export interface DiffObject {
  /** CVAT client ID of a current object; null for hand-off objects, which are not on the canvas. */
  clientID: number | null;
  kind: "shape" | "tag";
  type: string;
  label: string;
  points: number[];
  rotation: number;
  attributes: Record<string, string>;
}

export interface FieldChange { name: string; before: string; after: string }

export interface HandoffChange {
  kind: "added" | "removed" | "modified";
  before: DiffObject | null;
  after: DiffObject | null;
  label: { before: string; after: string } | null;
  moved: boolean;
  attributes: FieldChange[];
}

export interface HandoffComparison { changes: HandoffChange[]; unchanged: number }

/** Points closer than this (in image pixels) are the same: saving can round coordinates. */
const POINT_TOLERANCE = 0.5;
/** A box that still overlaps its hand-off box this much is the same object, edited. */
const MIN_OVERLAP = 0.3;

function sameGeometry(a: DiffObject, b: DiffObject): boolean {
  return a.type === b.type && a.points.length === b.points.length &&
    a.points.every((value, index) => Math.abs(value - b.points[index]) <= POINT_TOLERANCE) &&
    Math.abs(a.rotation - b.rotation) <= POINT_TOLERANCE;
}

export function attributeChangesOf(before: DiffObject, after: DiffObject): FieldChange[] {
  const names = [...new Set([...Object.keys(before.attributes), ...Object.keys(after.attributes)])].sort();
  return names.map((name) => ({ name, before: before.attributes[name] ?? "", after: after.attributes[name] ?? "" }))
    .filter((change) => change.before !== change.after);
}

function identical(a: DiffObject, b: DiffObject): boolean {
  return a.kind === b.kind && a.label === b.label && sameGeometry(a, b) && !attributeChangesOf(a, b).length;
}

function bounds(object: DiffObject): [number, number, number, number] | null {
  if (object.kind !== "shape" || object.points.length < 2) return null;
  const xs = object.points.filter((_, index) => index % 2 === 0);
  const ys = object.points.filter((_, index) => index % 2 === 1);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

export function overlap(a: DiffObject, b: DiffObject): number {
  const first = bounds(a);
  const second = bounds(b);
  if (!first || !second) return 0;
  const width = Math.min(first[2], second[2]) - Math.max(first[0], second[0]);
  const height = Math.min(first[3], second[3]) - Math.max(first[1], second[1]);
  if (width <= 0 || height <= 0) return 0;
  const area = (box: number[]): number => Math.max(box[2] - box[0], 0) * Math.max(box[3] - box[1], 0);
  const union = area(first) + area(second) - width * height;
  return union > 0 ? (width * height) / union : 0;
}

export function compareHandoff(before: DiffObject[], after: DiffObject[]): HandoffComparison {
  const pairs = new Map<number, number>();
  const taken = new Set<number>();
  // Reserve untouched objects first, so an edited neighbour cannot claim them.
  before.forEach((old, index) => {
    const match = after.findIndex((item, candidate) => !taken.has(candidate) && identical(old, item));
    if (match !== -1) { pairs.set(index, match); taken.add(match); }
  });
  // Whole-image tags have no geometry: a tag of the same label is the same tag.
  before.forEach((old, index) => {
    if (pairs.has(index) || old.kind !== "tag") return;
    const matches = after.map((item, candidate) => ({ item, candidate }))
      .filter(({ item, candidate }) => !taken.has(candidate) && item.kind === "tag" && item.label === old.label);
    if (matches.length === 1) { pairs.set(index, matches[0].candidate); taken.add(matches[0].candidate); }
  });
  // Shapes pair by the best mutual overlap, so moving, resizing or relabelling a box is an edit.
  const scores: { index: number; candidate: number; score: number }[] = [];
  before.forEach((old, index) => {
    if (pairs.has(index)) return;
    after.forEach((item, candidate) => {
      if (taken.has(candidate)) return;
      const score = overlap(old, item);
      if (score >= MIN_OVERLAP) scores.push({ index, candidate, score });
    });
  });
  scores.sort((a, b) => b.score - a.score || a.index - b.index || a.candidate - b.candidate);
  for (const { index, candidate } of scores) {
    if (!pairs.has(index) && !taken.has(candidate)) { pairs.set(index, candidate); taken.add(candidate); }
  }
  const changes: HandoffChange[] = [];
  let unchanged = 0;
  before.forEach((old, index) => {
    const candidate = pairs.get(index);
    if (candidate === undefined) {
      changes.push({
        kind: "removed", before: old, after: null, label: null, moved: false, attributes: [],
      });
      return;
    }
    const current = after[candidate];
    if (identical(old, current)) { unchanged += 1; return; }
    changes.push({
      kind: "modified",
      before: old,
      after: current,
      label: old.label === current.label ? null : { before: old.label, after: current.label },
      moved: old.kind === "shape" && !sameGeometry(old, current),
      attributes: attributeChangesOf(old, current),
    });
  });
  after.forEach((item, candidate) => {
    if (!taken.has(candidate)) {
      changes.push({
        kind: "added", before: null, after: item, label: null, moved: false, attributes: [],
      });
    }
  });
  const order = { modified: 0, added: 1, removed: 2 };
  changes.sort((a, b) => order[a.kind] - order[b.kind]);
  return { changes, unchanged };
}

export interface DiffPart { op: "same" | "del" | "ins"; text: string }

/** Above this many token pairs the texts are shown as one replacement instead of a word diff. */
const MAX_DIFF_CELLS = 4_000_000;

/** Word-level difference: whitespace runs are kept as tokens so the joined parts reproduce both texts. */
export function wordDiff(before: string, after: string): DiffPart[] {
  const a = before.split(/(\s+)/).filter(Boolean);
  const b = after.split(/(\s+)/).filter(Boolean);
  const parts: DiffPart[] = [];
  const push = (op: DiffPart["op"], text: string): void => {
    const last = parts[parts.length - 1];
    if (last && last.op === op) last.text += text; else parts.push({ op, text });
  };
  if (a.length * b.length > MAX_DIFF_CELLS) {
    if (before) push("del", before);
    if (after) push("ins", after);
    return parts;
  }
  const width = b.length + 1;
  const lengths = new Uint32Array((a.length + 1) * width);
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      lengths[i * width + j] = a[i] === b[j] ? lengths[(i + 1) * width + j + 1] + 1 :
        Math.max(lengths[(i + 1) * width + j], lengths[i * width + j + 1]);
    }
  }
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { push("same", a[i]); i += 1; j += 1; } else if (lengths[(i + 1) * width + j] >= lengths[i * width + j + 1]) {
      push("del", a[i]); i += 1;
    } else { push("ins", b[j]); j += 1; }
  }
  while (i < a.length) { push("del", a[i]); i += 1; }
  while (j < b.length) { push("ins", b[j]); j += 1; }
  return parts;
}
