import assert from "node:assert/strict";
import { test } from "node:test";
import { openEngagementLabel } from "../../cvat-ui/src/components/dataset-hub/pages/engagement-progress.ts";

const jobs = (stage: "annotation" | "validation" | "acceptance", state: string, count: number) =>
  Array.from({ length: count }, () => ({ stage, state }));

test("one submitted job does not turn an unfinished batch into a waiting one", () => {
  assert.equal(openEngagementLabel([...jobs("annotation", "new", 733), ...jobs("validation", "new", 209),
    ...jobs("acceptance", "new", 16)]), "Đang thực hiện · 16 job chờ nghiệm thu");
  assert.equal(openEngagementLabel([...jobs("acceptance", "completed", 90), ...jobs("annotation", "rejected", 1),
    ...jobs("acceptance", "in progress", 2)]), "Đang thực hiện · 2 job chờ nghiệm thu");
});

test("a batch waits for acceptance once every remaining job has reached it", () => {
  assert.equal(openEngagementLabel([...jobs("acceptance", "completed", 5), ...jobs("acceptance", "new", 1)]), "Chờ nghiệm thu");
});

test("a batch with nothing submitted, or only accepted and unfinished jobs, is in progress", () => {
  assert.equal(openEngagementLabel(jobs("annotation", "new", 3)), "Đang thực hiện");
  assert.equal(openEngagementLabel([...jobs("acceptance", "completed", 5), ...jobs("validation", "new", 1)]), "Đang thực hiện");
});
