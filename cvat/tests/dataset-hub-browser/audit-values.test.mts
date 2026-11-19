import assert from "node:assert/strict";
import { test } from "node:test";
import {
  cvatActionParts, isChange, plainValue,
} from "../../cvat-ui/src/components/dataset-hub/pages/audit-values.ts";

test("changes are exactly {before, after}", () => {
  assert.equal(isChange({ before: 1, after: 2 }), true);
  assert.equal(isChange({ before: null, after: [3] }), true);
  assert.equal(isChange({ before: 1, after: 2, extra: 3 }), false);
  assert.equal(isChange([1, 2]), false);
  assert.equal(isChange(null), false);
});

test("values read plainly, empty ones as a dash", () => {
  assert.equal(plainValue(null), "—");
  assert.equal(plainValue(""), "—");
  assert.equal(plainValue([]), "—");
  assert.equal(plainValue([4, 5]), "4, 5");
  assert.equal(plainValue({ a: 1 }), "{\"a\":1}");
  assert.equal(plainValue(0), "0");
});

test("CVAT scopes split into verb and object; Hub actions do not", () => {
  assert.deepEqual(cvatActionParts("update:job"), { verb: "update", object: "job" });
  assert.equal(cvatActionParts("job.assigned"), null);
  assert.equal(cvatActionParts("update:job:extra"), null);
});
