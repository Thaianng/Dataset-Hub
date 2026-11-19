import assert from "node:assert/strict";
import { test } from "node:test";
import {
  acceptanceRate, groupPerformance, sumValues, type GroupedPerson,
} from "../../cvat-ui/src/components/dataset-hub/pages/performance-groups.ts";

type Key = "accepted" | "rejected";
const keys = ["accepted", "rejected"] as const;
const person = (id: number, role: GroupedPerson<Key>["role"], groupId: number | null,
  values: GroupedPerson<Key>["values"]): GroupedPerson<Key> => ({ id, name: `p${id}`, role, groupId, values });

test("people fall under their group, then ungrouped annotators, staff and former members", () => {
  const groups = [{ id: 1, name: "A" }, { id: 2, name: "B" }, { id: 3, name: "Empty" }];
  const buckets = groupPerformance(keys, groups, [
    person(10, "annotator", 1, { accepted: 4, rejected: 1 }),
    person(11, "annotator", 1, { accepted: 6, rejected: 0 }),
    person(12, "annotator", 2, { accepted: 1, rejected: 2 }),
    person(13, "annotator", null, { accepted: 0, rejected: 0 }),
    person(14, "annotator", 99, { accepted: 3, rejected: 0 }),
    person(15, "reviewer", null, { accepted: 0, rejected: 0 }),
    person(16, "administrator", null, { accepted: 0, rejected: 0 }),
    person(17, "former", null, { accepted: 2, rejected: 1 }),
  ]);
  assert.deepEqual(buckets.map((bucket) => [bucket.key, bucket.people.map((row) => row.id)]), [
    ["group-1", [10, 11]], ["group-2", [12]], ["ungrouped", [13, 14]], ["staff", [15, 16]], ["former", [17]],
  ]);
  assert.deepEqual(buckets[0].totals, { accepted: 10, rejected: 1 });
  assert.equal(buckets[0].name, "A");
  assert.deepEqual(buckets[2].totals, { accepted: 3, rejected: 0 }, "a group the viewer cannot see counts as ungrouped");
});

test("missing statistics make a subtotal unknown instead of undercounting", () => {
  assert.equal(sumValues(keys, [{ accepted: 1, rejected: 0 }, null]), null);
  assert.deepEqual(sumValues(keys, []), { accepted: 0, rejected: 0 });
  const [bucket] = groupPerformance(keys, [{ id: 1, name: "A" }], [person(1, "annotator", 1, null)]);
  assert.equal(bucket.totals, null);
});

test("acceptance rate covers reviewed images only", () => {
  assert.equal(acceptanceRate(0, 0), null);
  assert.equal(acceptanceRate(3, 1), 0.75);
});
