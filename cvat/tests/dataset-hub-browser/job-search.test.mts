import assert from "node:assert/strict";
import { test } from "node:test";
import { byJobId, jobSearchTerms, matchesJobSearch } from "../../cvat-ui/src/components/dataset-hub/pages/job-search.ts";

test("job search reads ids as people type them and keeps jobs whose id starts with one", () => {
  const ids = [979, 965, 1243, 1434, 1441, 1442, 1443, 1493, 2042, 2048];
  const find = (text: string) => ids.filter((id) => matchesJobSearch(id, jobSearchTerms(text)));
  assert.deepEqual(find(""), ids);
  assert.deepEqual(find("   "), ids);
  assert.deepEqual(find("#1493"), [1493]);
  assert.deepEqual(find("1493, 1443 979"), [979, 1443, 1493]);
  assert.deepEqual(find("144"), [1441, 1442, 1443]);
  assert.deepEqual(find("job 20"), [2042, 2048]);
  assert.deepEqual(find("5555"), []);
  assert.deepEqual([{ id: 2048 }, { id: 965 }, { id: 1443 }].sort(byJobId).map((job) => job.id), [965, 1443, 2048]);
});
