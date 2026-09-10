import { test, expect } from "@playwright/test";
import { compareLabels, labelObjects } from "../../../cvat-ui/src/components/dataset-hub/pages/workspace/labelObjects.ts";
import type { ImageLabels, JsonValue } from "../../../cvat-ui/src/components/dataset-hub/api/types";

function objects(annotations: JsonValue[]) {
  const entry: ImageLabels = { annotation_set_id: "test", task: "object-detection", source_system: "test",
    created_by: "test", created_at: "2026-01-01T00:00:00Z", review_status: "pending",
    annotation_format: "coco", label: { annotations } };
  return labelObjects([entry]);
}
const original = { category_name: "text", bbox: [10, 20, 80.77, 26.68], area: 2154.94, reading_order: 1, score: 1 };
const exported = { category_name: "text", bbox: [10, 20, 80.76999999999998, 26.680000000000064],
  area: 2154.9436000000046, segmentation: [], iscrowd: 0, cvat_shape_ids: [100] };

test("COCO roundtrip does not add or remove unchanged labels", () => {
  expect(compareLabels(objects([original]), objects([exported]))).toEqual([]);
  expect(compareLabels(objects([exported]), objects([original]))).toEqual([]);
});
test("legacy labels match a moved box or renamed category as an edit", () => {
  for (const edited of [{ ...exported, bbox: [11, 20, 80.77, 26.68] }, { ...exported, category_name: "table" }]) {
    expect(compareLabels(objects([original]), objects([edited])).map((change) => change.kind)).toEqual(["modified"]);
    expect(compareLabels(objects([edited]), objects([original])).map((change) => change.kind)).toEqual(["modified"]);
  }
});
test("reserve unchanged objects before matching edits and keep additions and removals", () => {
  const moved = { ...exported, bbox: [12, 20, 80.77, 26.68] };
  const far = { ...exported, bbox: [500, 500, 10, 10] };
  expect(compareLabels(objects([original, moved]), objects([moved, far])).map((change) => change.kind)).toEqual(["removed", "added"]);
  expect(compareLabels(objects([original, original]), objects([exported])).map((change) => change.kind)).toEqual(["removed"]);
});
