import { appendFileSync, readFileSync } from "node:fs";
import { createHash, randomUUID } from "node:crypto";
import { test, expect, type APIResponse } from "@playwright/test";

test("merge keeps source-specific labels, CVAT workspaces and reversible versions independent", async ({ page, browser, baseURL }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Uses isolated datasets and real CVAT tasks");
  test.setTimeout(360_000);
  page.setDefaultTimeout(30_000);
  const credentials: { username: string; password: string } = JSON.parse(readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Login requires a CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value, Referer: page.url() };
  const hub = "/api/dataset-hub/v1";
  const sourceIds = [randomUUID(), randomUUID()];
  let viewerId: string | null = null;
  const viewer = await browser.newContext({ baseURL });
  const created: string[] = [];
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  async function checked(response: APIResponse, status: number): Promise<APIResponse> {
    expect(response.status(), await response.text()).toBe(status);
    return response;
  }
  async function labels(id: string, hash: string): Promise<string> {
    const response = await checked(await page.request.post(`${hub}/datasets/${id}/workspace/images/${hash}`, {
      headers, data: { version: null, revision: null, history_cursor: null },
    }), 200);
    return JSON.stringify((await response.json()).labels);
  }
  async function waitForSync(taskId: number): Promise<void> {
    await expect.poll(async () => {
      const response = await checked(await page.request.get(`${hub}/cvat/tasks/${taskId}/sync`), 200);
      const state: { state: string; error: string | null } = await response.json();
      if (state.error) throw new Error(state.error);
      return state.state;
    }, { timeout: 60_000 }).toBe("synced");
  }
  async function freeze(id: string): Promise<void> {
    await page.goto(`/datasets/${id}?tab=versions`);
    await page.getByTestId("dataset-freeze-open").click();
    await page.locator("#freeze-version-name").fill("before-merge-test");
    const pending = page.waitForResponse((response) => new URL(response.url()).pathname === `${hub}/versions` && response.request().method() === "POST");
    await page.getByTestId("cvat-freeze-version").click();
    await checked(await pending, 201);
    await expect(page.getByTestId("version-card-before-merge-test")).toBeVisible();
  }
  try {
    const images = await page.evaluate(() => ["#ee5365", "#2088b3", "#73a43e"].map((color) => {
      const canvas = document.createElement("canvas"); canvas.width = 80; canvas.height = 60;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("Image fixture requires a canvas context");
      context.fillStyle = color; context.fillRect(0, 0, 80, 60);
      return canvas.toDataURL("image/png").split(",")[1];
    }));
    const buffers = images.map((image) => Buffer.from(image, "base64"));
    const hashes = buffers.map((buffer) => createHash("sha256").update(buffer).digest("hex"));
    for (const [index, id] of sourceIds.entries()) {
      await checked(await page.request.post(`${hub}/datasets`, { headers, data: {
        dataset_id: id, slug: `merge-source-${id}`, pretty_name: `Nguồn gộp ${index + 1}`, is_synthetic: index === 1,
      } }), 201);
      created.push(id);
      await page.goto(`/datasets/${id}?tab=viewer`);
      await page.getByTestId("workspace-update-open").click();
      const names = index === 0 ? ["shared.png", "collision.png"] : ["collision.png", "shared.png"];
      const members = [buffers[0], buffers[index + 1]];
      await page.getByTestId("workspace-update-images").setInputFiles(members.map((buffer, position) => ({ name: names[position], mimeType: "image/png", buffer })));
      await page.getByTestId("workspace-update-labels").setInputFiles({ name: "labels.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({
        images: members.map((_, position) => ({ id: position + 1, file_name: names[position], width: 80, height: 60 })),
        categories: [{ id: 1, name: "object" }],
        annotations: members.map((_, position) => ({ id: position + 1, image_id: position + 1, category_id: 1,
          bbox: [5, 5, 20 + index, 20], area: 400, iscrowd: 0, text: `source-${index}-image-${position}` })),
      })) });
      const updating = page.waitForResponse((response) => new URL(response.url()).pathname === `${hub}/datasets/${id}/workspace/updates` && response.request().method() === "POST");
      await page.getByTestId("workspace-update-submit").click();
      await checked(await updating, 200);
      await expect(page.getByTestId("workspace-update-dialog")).toHaveCount(0);
    }
    const username = `merge-viewer-${randomUUID().slice(0, 8)}`;
    const password = randomUUID();
    const identity = await (await checked(await page.request.post(`${hub}/admin/users`, { headers,
      data: { username, password, display_name: username, is_admin: false, email: "" },
    }), 201)).json();
    viewerId = identity.user_id;
    appendFileSync(new URL("../../../../.state/dataset-merge-viewers.jsonl", import.meta.url), JSON.stringify({ user_id: viewerId, username }) + "\n");
    await checked(await viewer.request.post("/api/auth/login", { data: { username, password } }), 200);
    const viewerCsrf = (await viewer.cookies()).find((cookie) => cookie.name === "csrftoken");
    if (!viewerCsrf || !baseURL) throw new Error("Viewer login requires CSRF and base URL");
    const viewerHeaders = { "X-CSRFToken": viewerCsrf.value, Referer: baseURL };
    for (const id of sourceIds) await checked(await page.request.put(`${hub}/datasets/${id}/members`, {
      headers, data: { display_name: username, role: "viewer" },
    }), 200);
    await checked(await viewer.request.post(`${hub}/datasets/merge/preview`, { headers: viewerHeaders, data: { source_ids: sourceIds } }), 403);
    await checked(await page.request.put(`${hub}/datasets/${sourceIds[0]}/members`, { headers, data: { display_name: username, role: "editor" } }), 200);
    await checked(await viewer.request.post(`${hub}/datasets/merge/preview`, { headers: viewerHeaders, data: { source_ids: sourceIds } }), 403);
    await checked(await page.request.put(`${hub}/datasets/${sourceIds[1]}/members`, { headers, data: { display_name: username, role: "editor" } }), 200);
    await checked(await viewer.request.post(`${hub}/datasets/merge/preview`, { headers: viewerHeaders, data: { source_ids: sourceIds } }), 200);
    await checked(await page.request.post(`${hub}/datasets/merge/preview`, { headers, data: { source_ids: [sourceIds[0], sourceIds[0]] } }), 422);
    const kie = Buffer.from(JSON.stringify({
      images: [{ id: 1, file_name: "collision.png", width: 80, height: 60 }, { id: 2, file_name: "shared.png", width: 80, height: 60 }],
      categories: [{ id: 1, name: "KIE" }],
      annotations: [1, 2].map((id) => ({ id, image_id: id, category_id: 1,
        text: `kie-source-1-image-${id}`, document_annotation: { kind: "kie", key: "invoice" } })),
    }));
    const uploaded = await (await checked(await page.request.post(`${hub}/uploads/direct`, { headers,
      multipart: { dataset_id: sourceIds[1], source_system: "merge-test", files: { name: "kie.json", mimeType: "application/json", buffer: kie } },
    }), 200)).json();
    await checked(await page.request.post(`${hub}/annotations/commit`, { headers, data: {
      annotation_set_id: randomUUID(), dataset_id: sourceIds[1], task: "key-information-extraction",
      annotation_format: "coco", media_type: "application/json", source_system: "merge-test",
      original_name: "kie.json", landing_key: uploaded.items[0].landing_key, created_by: credentials.username,
      assets: [hashes[0], hashes[2]],
    } }), 201);
    await page.goto(`/datasets/${sourceIds[0]}?tab=info`);
    await page.getByTestId("dataset-merge-open").click();
    await page.getByTestId("dataset-merge-search").fill(`merge-source-${sourceIds[1]}`);
    await page.getByTestId("dataset-merge-search").press("Enter");
    await page.getByTestId("dataset-merge-source").click();
    await page.getByTestId("dataset-merge-source").locator("input").press("Enter");
    await page.getByTestId("dataset-merge-preview").click();
    await expect(page.getByTestId("dataset-merge-summary")).toBeVisible();
    await page.getByTestId("dataset-merge-name").fill("Dataset gộp · Kiểm tra ảnh trùng");
    await page.getByTestId("dataset-merge-slug").fill(`merge-result-${randomUUID()}`);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.screenshot({ path: "../../../.state/dataset-merge-desktop.png" });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByTestId("dataset-merge-submit").scrollIntoViewIfNeeded();
    const bounds = await page.getByTestId("dataset-merge-dialog").boundingBox();
    if (!bounds) throw new Error("Merge dialog requires visible bounds");
    expect(bounds.x).toBeGreaterThanOrEqual(0);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(390);
    await page.screenshot({ path: "../../../.state/dataset-merge-mobile.png" });
    const pendingMerge = page.waitForResponse((response) => new URL(response.url()).pathname === `${hub}/datasets/merge` && response.request().method() === "POST");
    await page.getByTestId("dataset-merge-submit").click();
    const merged = await (await checked(await pendingMerge, 201)).json();
    created.push(merged.dataset_id);
    expect(merged.n_assets).toBe(3);
    expect(merged.is_synthetic).toBe(true);
    expect(merged.n_frozen_versions).toBe(0);
    expect(await labels(merged.dataset_id, hashes[0])).toContain("source-0-image-0");
    expect(await labels(merged.dataset_id, hashes[1])).toContain("source-0-image-1");
    expect(await labels(merged.dataset_id, hashes[2])).toContain("source-1-image-1");
    await page.setViewportSize({ width: 1440, height: 1000 });
    expect(await labels(merged.dataset_id, hashes[0])).toContain("kie-source-1-image-1");
    await expect.poll(async () => {
      const result = await (await checked(await page.request.post(`${hub}/datasets/search`, { headers, data: { query: merged.slug } }), 200)).json();
      const row = result.items.find((item: { dataset_id: string }) => item.dataset_id === merged.dataset_id);
      if (!row) throw new Error("Merged dataset disappeared from catalog");
      if (row.task_coverage_state === "failed") throw new Error(row.task_coverage_error);
      return row.task_coverage_state;
    }, { timeout: 60_000 }).toBe("ready");
    await freeze(merged.dataset_id);
    const frozenLabels = await checked(await page.request.post(`${hub}/datasets/${merged.dataset_id}/workspace/images/${hashes[0]}`, {
      headers, data: { version: "before-merge-test", revision: null, history_cursor: null },
    }), 200);
    expect(JSON.stringify((await frozenLabels.json()).labels)).toContain("kie-source-1-image-1");
    const sourceTasks: number[] = [];
    for (const id of sourceIds) {
      const tasks: { task_id: number }[] = await (await checked(await page.request.post(`${hub}/datasets/${id}/cvat/provision`, {
        headers, data: { task: "object-detection", labels: ["object"], capacity: 10 }, timeout: 120_000,
      }), 201)).json();
      expect(tasks).toHaveLength(1);
      sourceTasks.push(tasks[0].task_id);
      await waitForSync(tasks[0].task_id);
    }
    await freeze(sourceIds[0]);
    const jobs = await (await checked(await page.request.get(`/api/jobs?task_id=${sourceTasks[0]}`), 200)).json();
    const annotationPath = `/api/jobs/${jobs.results[0].id}/annotations`;
    const before = await checked(await page.request.get(annotationPath), 200);
    const native = await before.json();
    const attribute = native.shapes.flatMap((shape: { attributes: { value: string }[] }) => shape.attributes).find((item: { value: string }) => item.value === "source-0-image-0");
    if (!attribute) throw new Error("Expected imported source annotation in CVAT");
    attribute.value = "saved-in-cvat-before-merge";
    const generation = before.headers()["x-hub-generation"];
    if (!generation) throw new Error("CVAT edits require workspace generation");
    await checked(await page.request.patch(`${annotationPath}?action=update`, { headers: { ...headers, "X-Hub-Generation": generation }, data: native }), 200);
    await waitForSync(sourceTasks[0]);
    const preview = await (await checked(await page.request.post(`${hub}/datasets/merge/preview`, { headers, data: { source_ids: sourceIds } }), 200)).json();
    expect(preview.n_assets).toBe(3);
    expect(preview.duplicate_images).toBe(1);
    expect(preview.overlapping_label_tasks).toBe(1);
    const nextId = randomUUID();
    const body = { source_ids: sourceIds, dataset_id: nextId, slug: `merge-cvat-${nextId}`, pretty_name: "Merged CVAT snapshots", preferred_source_id: sourceIds[0],
      expected_revisions: Object.fromEntries(preview.sources.map((source: { dataset_id: string; working_content_revision: number }) => [source.dataset_id, source.working_content_revision])) };
    const stale = await page.request.post(`${hub}/datasets/merge`, { headers, data: { ...body, expected_revisions: { ...body.expected_revisions, [sourceIds[0]]: -1 } } });
    expect(stale.status()).toBe(409);
    await checked(await page.request.post(`${hub}/datasets/merge`, { headers, data: body }), 201);
    created.push(nextId);
    await checked(await page.request.post(`${hub}/datasets/merge`, { headers, data: body }), 201);
    expect(await labels(nextId, hashes[0])).toContain("saved-in-cvat-before-merge");
    expect((await (await checked(await page.request.get(`${hub}/datasets/${sourceIds[0]}`), 200)).json()).n_frozen_versions).toBe(1);
    const provisioned: { task_id: number }[] = await (await checked(await page.request.post(`${hub}/datasets/${nextId}/cvat/provision`, {
      headers, data: { task: "object-detection", labels: ["object"], capacity: 10 }, timeout: 120_000,
    }), 201)).json();
    expect(provisioned).toHaveLength(1);
    expect(sourceTasks).not.toContain(provisioned[0].task_id);
    const mergedNative = await checked(await page.request.get(`/api/tasks/${provisioned[0].task_id}/annotations`), 200);
    const nativeMerged = await mergedNative.json();
    expect(nativeMerged.shapes).toHaveLength(3);
    expect(nativeMerged.tags).toHaveLength(2);
    await waitForSync(provisioned[0].task_id);
    for (const id of sourceIds) await checked(await page.request.delete(`${hub}/datasets/${id}`, { headers }), 204);
    expect(await labels(merged.dataset_id, hashes[2])).toContain("source-1-image-1");
    const state = await (await checked(await page.request.get(`${hub}/datasets/${merged.dataset_id}/working-state`), 200)).json();
    await checked(await page.request.post(`${hub}/datasets/${merged.dataset_id}/versions/before-merge-test/revert`, {
      headers, data: { expected_generation: state.generation, confirm_version: "before-merge-test" },
    }), 200);
    expect(await labels(merged.dataset_id, hashes[1])).toContain("source-0-image-1");
    expect(await labels(merged.dataset_id, hashes[0])).toContain("kie-source-1-image-1");
    expect(pageErrors).toEqual([]);
  } finally {
    await viewer.close();
    if (viewerId) await checked(await page.request.delete(`${hub}/admin/users/${viewerId}`, { headers }), 204);
    for (const id of created.reverse()) {
      const response = await page.request.delete(`${hub}/datasets/${id}`, { headers });
      expect([204, 404], await response.text()).toContain(response.status());
    }
  }
});
