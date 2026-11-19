/** Group partner performance by reviewer-managed group, with per-group subtotals. */

export type PerformanceRole = "administrator" | "reviewer" | "annotator" | "former";
export type PerformanceValues<K extends string> = Record<K, number>;

export type GroupedPerson<K extends string> = {
  id: number; name: string; role: PerformanceRole; groupId: number | null;
  /** `null` when an older engagement did not record image statistics. */
  values: PerformanceValues<K> | null;
};

/**
 * A group, then people outside every visible group: annotators, then reviewers and
 * partner administrators, then accounts that have left the partner.
 */
export type BucketKind = "group" | "ungrouped" | "staff" | "former";

/** Message keys for the buckets that are not partner groups. */
export const bucketLabels = {
  ungrouped: "Chưa vào nhóm", staff: "Reviewer & quản trị", former: "Ngoài danh sách thành viên",
} as const;

export type PerformanceBucket<K extends string> = {
  key: string; kind: BucketKind; groupId: number | null; name: string | null;
  people: GroupedPerson<K>[]; totals: PerformanceValues<K> | null;
};

export function sumValues<K extends string>(
  keys: readonly K[], rows: readonly (PerformanceValues<K> | null)[],
): PerformanceValues<K> | null {
  if (rows.some((row) => row === null)) return null;
  const total = {} as PerformanceValues<K>;
  for (const key of keys) total[key] = rows.reduce((sum, row) => sum + (row as PerformanceValues<K>)[key], 0);
  return total;
}

export function groupPerformance<K extends string>(
  keys: readonly K[], groups: readonly { id: number; name: string }[], people: readonly GroupedPerson<K>[],
): PerformanceBucket<K>[] {
  const known = new Set(groups.map((group) => group.id));
  const outside = people.filter((person) => person.groupId === null || !known.has(person.groupId));
  const buckets: Omit<PerformanceBucket<K>, "totals">[] = [
    ...groups.map((group) => ({
      key: `group-${group.id}`,
      kind: "group" as const,
      groupId: group.id,
      name: group.name,
      people: people.filter((person) => person.groupId === group.id),
    })),
    {
      key: "ungrouped",
      kind: "ungrouped",
      groupId: null,
      name: null,
      people: outside.filter((person) => person.role === "annotator"),
    },
    {
      key: "staff",
      kind: "staff",
      groupId: null,
      name: null,
      people: outside.filter((person) => person.role === "reviewer" || person.role === "administrator"),
    },
    {
      key: "former",
      kind: "former",
      groupId: null,
      name: null,
      people: outside.filter((person) => person.role === "former"),
    },
  ];
  return buckets.filter((bucket) => bucket.people.length > 0)
    .map((bucket) => ({ ...bucket, totals: sumValues(keys, bucket.people.map((person) => person.values)) }));
}

/** Share of reviewed images that were approved; `null` before any review. */
export function acceptanceRate(accepted: number, rejected: number): number | null {
  const reviewed = accepted + rejected;
  return reviewed ? accepted / reviewed : null;
}
