import { readFileSync } from "node:fs";
import { createHash, randomUUID } from "node:crypto";
import { test, expect, type APIResponse } from "@playwright/test";
import type { ImageLabels, JsonValue } from "../../../cvat-ui/src/components/dataset-hub/api/types";

test("one dataset retains Image-to-Text and OCR through upload, CVAT Save and revert", async ({ page }) => {
  test.skip(!process.env.CVAT_MULTITASK_AUTH, "Requires an authenticated live Hub, S3 and CVAT");
  test.setTimeout(300_000);
  const auth: { base_url: string; token: string } = JSON.parse(readFileSync(process.env.CVAT_MULTITASK_AUTH!, "utf8"));
  if (!auth.base_url || !auth.token) throw new Error("The integration fixture requires a Hub URL and token");
  const headers = { Authorization: `${auth.token.includes(".") ? "Bearer" : "Token"} ${auth.token}` };
  await page.context().route(`${new URL(auth.base_url).origin}/**`, route =>
    route.continue({ headers: { ...route.request().headers(), ...headers } }));
  const hub = `${auth.base_url}/api/dataset-hub/v1`;
  const id = randomUUID();
  const slug = `multitask-${id}`;
  const root = `${hub}/datasets/${id}`;
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  async function checked(response: APIResponse, status: number): Promise<APIResponse> {
    expect(response.status(), await response.text()).toBe(status);
    return response;
  }
  async function upload(name: string, buffer: Buffer, mimeType: string): Promise<{ landing_key: string; original_name: string }> {
    const result: { items: { landing_key: string; original_name: string }[] } = await (await checked(await page.request.post(
      `${hub}/uploads/direct`, { headers, multipart: { dataset_id: id, source_system: "multitask-test",
        expand_archives: "false", files: { name, mimeType, buffer } } }), 200)).json();
    expect(result.items).toHaveLength(1);
    return { landing_key: result.items[0].landing_key, original_name: result.items[0].original_name };
  }
  async function updateLabels(task: string, text: string, hash: string): Promise<void> {
    const file = await upload(`${task}.jsonl`, Buffer.from(JSON.stringify({ file_name: "page.png", text }) + "\n"), "application/x-ndjson");
    const identifier = randomUUID();
    await checked(await page.request.post(`${hub}/annotations/commit`, { headers, data: {
      annotation_set_id: identifier, dataset_id: id, task, annotation_format: "jsonl", media_type: "application/x-ndjson",
      source_system: "workspace-upload", ...file, assets: [hash], created_by: "multitask-test", metadata: {},
    } }), 201);
    const state: { generation: number } = await (await checked(await page.request.get(`${root}/working-state`, { headers }), 200)).json();
    await checked(await page.request.post(`${root}/workspace/updates`, { headers, data: {
      update_id: randomUUID(), expected_generation: state.generation, remove_hashes: [], annotation_set_ids: [identifier],
    }, timeout: 120_000 }), 200);
  }
  async function waitForSync(task: number): Promise<void> {
    await expect.poll(async () => {
      const state: { state: string; error: string | null } = await (await checked(await page.request.get(
        `${hub}/cvat/tasks/${task}/sync`, { headers }), 200)).json();
      if (state.error) throw new Error(state.error);
      return state.state;
    }, { timeout: 60_000 }).toBe("synced");
  }
  async function imageLabels(hash: string, version: string | null): Promise<ImageLabels[]> {
    const workspace: { labels: ImageLabels[] } = await (await checked(await page.request.post(
      `${root}/workspace/images/${hash}`, { headers, data: { version, revision: null, history_cursor: null } }), 200)).json();
    expect(workspace.labels.map(label => label.task).sort()).toEqual(["image-text-to-text", "text-recognition"]);
    return workspace.labels;
  }
  await checked(await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: id, slug, pretty_name: "Multitask integration", task_categories: ["text-recognition"],
  } }), 201);
  try {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`${auth.base_url}/datasets/${id}?tab=info`);
    await page.getByTestId("dataset-info-edit").click();
    await page.getByTestId("metadata-task-search").fill("image-text-to-text");
    await page.getByTestId("metadata-task-image-text-to-text").click();
    await expect(page.getByTestId("metadata-task-remove-text-recognition")).toBeVisible();
    await expect(page.getByTestId("metadata-task-remove-image-text-to-text")).toBeVisible();
    const saving = page.waitForResponse(response => response.url() === root && response.request().method() === "PATCH");
    await page.getByTestId("dataset-edit-save").click();
    await checked(await saving, 200);
    const saved: { task_categories: string[] } = await (await checked(await page.request.get(root, { headers }), 200)).json();
    expect(saved.task_categories.sort()).toEqual(["image-text-to-text", "text-recognition"]);

    const png = await page.evaluate(color => {
      const canvas = document.createElement("canvas"); canvas.width = 96; canvas.height = 64;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("Image fixtures require a canvas context");
      context.fillStyle = color; context.fillRect(0, 0, 96, 64);
      return canvas.toDataURL("image/png").split(",")[1];
    }, `#${randomUUID().replaceAll("-", "").slice(0, 6)}`);
    const bytes = Buffer.from(png, "base64");
    const hash = createHash("sha256").update(bytes).digest("hex");
    const image = await upload("page.png", bytes, "image/png");
    await checked(await page.request.post(`${hub}/ingest/commit`, { headers,
      data: { dataset_id: id, batch_id: randomUUID(), source_system: "multitask-test", items: [image] } }), 200);
    await updateLabels("text-recognition", "OCR original", hash);
    await updateLabels("image-text-to-text", "Initial description", hash);
    const assignments: { task_id: number; label_tasks: string[] }[] = await (await checked(await page.request.post(
      `${root}/cvat/provision`, { headers, data: { task: "text-recognition", labels: ["OCR"], capacity: 10 }, timeout: 120_000 }), 201)).json();
    expect(assignments).toHaveLength(1);
    const task = assignments[0].task_id;
    await waitForSync(task);
    await updateLabels("image-text-to-text", "A document for Image-to-Text", hash);
    await waitForSync(task);
    expect(JSON.stringify(await imageLabels(hash, null))).toContain("A document for Image-to-Text");
    const scoped: { label_tasks: string[] }[] = await (await checked(await page.request.get(`${root}/cvat/tasks`, { headers }), 200)).json();
    expect(scoped[0].label_tasks).not.toContain("image-text-to-text");
    for (const category of ["image-text-to-text", "text-recognition"]) {
      const result: { items: { dataset_id: string }[] } = await (await checked(await page.request.post(`${hub}/datasets/search`, {
        headers, data: { query: slug, task_categories: [category] },
      }), 200)).json();
      expect(result.items.map(item => item.dataset_id)).toEqual([id]);
    }
    await page.goto(`${auth.base_url}/datasets/${id}?tab=viewer`);
    await page.getByTestId("viewer-mode-table").click();
    await page.getByTestId(`image-open-${hash}`).click();
    await expect(page.getByTestId("image-label-text")).toHaveCount(2);
    expect((await page.getByTestId("image-label-text").allTextContents()).sort()).toEqual(["A document for Image-to-Text", "OCR original"]);
    await page.screenshot({ path: "/tmp/dataset-multitask.png", animations: "disabled" });

    const jobs: { results: { id: number }[] } = await (await checked(await page.request.get(
      `${auth.base_url}/api/jobs?task_id=${task}`, { headers }), 200)).json();
    expect(jobs.results).toHaveLength(1);
    const nativeUrl = `${auth.base_url}/api/jobs/${jobs.results[0].id}/annotations`;
    const loaded = await checked(await page.request.get(nativeUrl, { headers }), 200);
    const native: { version: number; shapes: JsonValue[]; tracks: JsonValue[];
      tags: { id: number; frame: number; label_id: number; attributes: { spec_id: number; value: string }[] }[] } = await loaded.json();
    expect(native.tags).toHaveLength(1);
    const guardHeaders = { ...headers, "X-Hub-Generation": loaded.headers()["x-hub-generation"],
      "X-Hub-Assignment": loaded.headers()["x-hub-assignment"] };
    expect(guardHeaders["X-Hub-Generation"]).toBeDefined();
    const tags = native.tags.map(({ id: identifier, ...tag }) => ({ ...tag,
      attributes: tag.attributes.map(attribute => ({ ...attribute, value: "OCR corrected on CVAT" })) }));
    await checked(await page.request.put(nativeUrl, { headers: guardHeaders, data: { ...native, tags } }), 200);
    await waitForSync(task);
    const corrected = JSON.stringify(await imageLabels(hash, null));
    expect(corrected).toContain("OCR corrected on CVAT");
    expect(corrected).toContain("A document for Image-to-Text");
    await checked(await page.request.post(`${hub}/versions`, { headers, data: {
      dataset_id: id, dataset_name: slug, dataset_version: "both-tasks", created_by: "multitask-test", selector: { dataset_id: id },
    }, timeout: 120_000 }), 201);
    await updateLabels("image-text-to-text", "Updated description", hash);
    const updated = JSON.stringify(await imageLabels(hash, null));
    expect(updated).toContain("OCR corrected on CVAT");
    expect(updated).toContain("Updated description");
    const frozen = JSON.stringify(await imageLabels(hash, "both-tasks"));
    expect(frozen).toContain("A document for Image-to-Text");
    expect(frozen).not.toContain("Updated description");
    const state: { generation: number } = await (await checked(await page.request.get(`${root}/working-state`, { headers }), 200)).json();
    await checked(await page.request.post(`${root}/versions/both-tasks/revert`, { headers,
      data: { expected_generation: state.generation, confirm_version: "both-tasks" }, timeout: 120_000 }), 200);
    await waitForSync(task);
    const restored = JSON.stringify(await imageLabels(hash, null));
    expect(restored).toContain("A document for Image-to-Text");
    expect(restored).toContain("OCR corrected on CVAT");
    expect(restored).not.toContain("Updated description");
    expect(errors).toEqual([]);
  } finally {
    await checked(await page.request.delete(root, { headers, timeout: 120_000 }), 204);
  }
});
