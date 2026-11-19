/** Pure helpers for audit detail values (no i18n, so Node tests can import them). */

export type Change = { before: unknown; after: unknown };

export function isChange(value: unknown): value is Change {
  return typeof value === "object" && value !== null && !Array.isArray(value) &&
    Object.keys(value).length === 2 && "before" in value && "after" in value;
}

export function plainValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.map(plainValue).join(", ") : "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/** `update:job` → `{ verb: "update", object: "job" }`; Hub actions use dots and return null. */
export function cvatActionParts(action: string): { verb: string; object: string } | null {
  const match = /^([a-z]+):([a-z]+)$/.exec(action);
  return match ? { verb: match[1], object: match[2] } : null;
}
