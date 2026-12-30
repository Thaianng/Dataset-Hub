import assert from "node:assert/strict";
import { test } from "node:test";
import { acceptedJobImages, jobStepLabel } from "../../cvat-ui/src/components/dataset-hub/pages/job-steps.ts";

test("each step has one name that says who the job waits for", () => {
  const name = (stage: string, state: string, partner = true): string => jobStepLabel({ stage, state }, partner);
  assert.equal(name("annotation", "in progress"), "Đang gán nhãn");
  assert.equal(name("validation", "new"), "Chờ đối tác duyệt");
  assert.equal(name("annotation", "completed"), "Chờ đối tác duyệt");
  assert.equal(name("acceptance", "new"), "Chờ nghiệm thu");
  assert.equal(name("acceptance", "completed"), "Đã nghiệm thu");
  assert.equal(name("annotation", "rejected"), "Cần sửa");
});

test("a job labeled in house never says it waits for a partner", () => {
  assert.equal(jobStepLabel({ stage: "validation", state: "new" }, false), "Chờ người duyệt");
});

test("only jobs we accepted count as accepted images", () => {
  assert.equal(acceptedJobImages([{ stage: "acceptance", state: "completed", images: 10 },
    { stage: "acceptance", state: "new", images: 7 }, { stage: "validation", state: "completed", images: 5 }]), 10);
});
