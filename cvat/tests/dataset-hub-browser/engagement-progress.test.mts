import assert from "node:assert/strict";
import { test } from "node:test";
import { openEngagementLabel } from "../../cvat-ui/src/components/dataset-hub/pages/engagement-progress.ts";

const jobs = (stage: "annotation" | "validation" | "acceptance", state: string, count: number, accepting = false) =>
  Array.from({ length: count }, () => ({ stage, state, accepting }));

test("a batch stays in the earliest step any job is still in", () => {
  assert.equal(openEngagementLabel(jobs("annotation", "new", 3)), "Đang gán nhãn");
  assert.equal(openEngagementLabel([...jobs("annotation", "in progress", 733), ...jobs("validation", "new", 209),
    ...jobs("acceptance", "new", 16)]), "Đang gán nhãn · 16 chờ nghiệm thu");
  assert.equal(openEngagementLabel([...jobs("validation", "new", 2), ...jobs("annotation", "rejected", 1)]), "Chờ đối tác duyệt");
  assert.equal(openEngagementLabel([...jobs("acceptance", "completed", 5), ...jobs("validation", "new", 1)]), "Chờ đối tác duyệt");
});

test("jobs sent back are named as such once nothing else is with the partner", () => {
  assert.equal(openEngagementLabel([...jobs("acceptance", "completed", 90), ...jobs("annotation", "rejected", 1),
    ...jobs("acceptance", "in progress", 2)]), "Đối tác đang sửa · 2 chờ nghiệm thu");
});

test("a fully submitted batch waits until someone is given its acceptance", () => {
  assert.equal(openEngagementLabel(jobs("acceptance", "new", 6)), "Chờ nghiệm thu");
  assert.equal(openEngagementLabel([...jobs("acceptance", "new", 5), ...jobs("acceptance", "new", 1, true)]),
    "Đang nghiệm thu · còn 6");
  assert.equal(openEngagementLabel([...jobs("acceptance", "completed", 5), ...jobs("acceptance", "new", 1)]),
    "Đang nghiệm thu · còn 1");
});
