import { readFileSync } from "node:fs";
import { createHash, randomUUID } from "node:crypto";
import { test, expect, type APIResponse } from "@playwright/test";

test("bulk image removal selects visible images, preserves frozen versions and restores CVAT", async ({ page }) => {
  test.skip(!process.env.CVAT_BULK_DELETE_AUTH, "Requires an authenticated live Hub and disposable S3/CVAT data");
  test.setTimeout(420_000);
  page.setDefaultTimeout(30_000);
  const auth: { base_url: string; token: string } = JSON.parse(readFileSync(process.env.CVAT_BULK_DELETE_AUTH!, "utf8"));
  if (!auth.token || !auth.base_url) throw new Error("The integration fixture requires a Hub URL and token");
  const headers = { Authorization: `${auth.token.includes(".") ? "Bearer" : "Token"} ${auth.token}` };
  await page.context().route(`${new URL(auth.base_url).origin}/**`, route =>
    route.continue({ headers: { ...route.request().headers(), ...headers } }));
  const hub = `${auth.base_url}/api/dataset-hub/v1`;
  const id = randomUUID();
  const root = `${hub}/datasets/${id}`;
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  async function checked(response: APIResponse, status: number): Promise<APIResponse> {
    expect(response.status(), await response.text()).toBe(status);
    return response;
  }
  async function waitForSync(task: number): Promise<void> {
    await expect.poll(async () => {
      const result: { state: string; error: string | null } = await (await checked(
        await page.request.get(`${hub}/cvat/tasks/${task}/sync`, { headers }), 200)).json();
      if (result.error) throw new Error(result.error);
      return result.state;
    }, { timeout: 60_000 }).toBe("synced");
  }
  await checked(await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: id, slug: `bulk-delete-${id}`, pretty_name: "Bulk removal integration", task_categories: ["object-detection"],
  } }), 201);
  try {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`${auth.base_url}/datasets/${id}?tab=viewer`);
    const images = await page.evaluate(() => ["#bd3050", "#237767", "#b48726"].map(color => {
      const canvas = document.createElement("canvas"); canvas.width = 80; canvas.height = 60;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("Image fixtures require a canvas context");
      context.fillStyle = color; context.fillRect(0, 0, 80, 60);
      return canvas.toDataURL("image/png").split(",")[1];
    }));
    const buffers = images.map(value => Buffer.from(value, "base64"));
    const hashes = buffers.map(buffer => createHash("sha256").update(buffer).digest("hex"));
    await page.getByTestId("workspace-update-open").click();
    await page.getByTestId("workspace-update-images").setInputFiles(buffers.map((buffer, index) => ({ name: `page-${index}.png`, mimeType: "image/png", buffer })));
    await page.getByTestId("workspace-update-labels").setInputFiles({ name: "labels.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({
      images: hashes.map((_, index) => ({ id: index + 1, file_name: `page-${index}.png`, width: 80, height: 60 })),
      categories: [{ id: 1, name: "object" }],
      annotations: hashes.slice(0, 2).map((_, index) => ({ id: index + 1, image_id: index + 1, category_id: 1,
        bbox: [5, 5, 20, 20], text: `Field ${index}`, area: 400, iscrowd: 0 })),
    })) });
    const uploading = page.waitForResponse(response => response.url() === `${root}/workspace/updates` && response.request().method() === "POST");
    await page.getByTestId("workspace-update-submit").click();
    expect((await uploading).status()).toBe(200);
    await expect(page.getByTestId("workspace-update-dialog")).toHaveCount(0);
    await page.getByTestId("viewer-mode-table").click();
    await expect(page.getByTestId("images-remove")).toBeDisabled();
    const ordered = await page.locator("tr[data-image-hash]").evaluateAll(rows => rows.map(row => {
      const hash = row.getAttribute("data-image-hash");
      if (!hash) throw new Error("Each image row requires its content hash");
      return hash;
    }));
    expect(ordered).toHaveLength(3);
    await page.getByTestId(`image-select-${ordered[0]}`).click();
    await page.getByTestId(`image-select-${ordered[2]}`).click({ modifiers: ["Shift"] });
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 3 ảnh");
    await page.getByTestId("image-selection-clear").click();
    await page.getByTestId("viewer-mode-grid").click();
    await page.getByTestId(`image-select-${ordered[0]}`).click();
    await page.getByTestId(`image-card-${ordered[2]}`).locator(".dataset-image-preview").click({ modifiers: ["Shift"] });
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 3 ảnh");
    await page.getByTestId(`image-card-${ordered[1]}`).locator(".dataset-image-preview").click({ modifiers: ["Control"] });
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 2 ảnh");
    await page.getByTestId("image-selection-clear").click();
    await page.getByTestId(`image-card-${ordered[2]}`).locator(".dataset-image-preview").click({ modifiers: ["Control"] });
    const firstCard = await page.getByTestId(`image-card-${ordered[0]}`).boundingBox();
    const secondCard = await page.getByTestId(`image-card-${ordered[1]}`).boundingBox();
    if (!firstCard || !secondCard) throw new Error("Marquee selection requires two visible image cards");
    await page.keyboard.down("Control");
    await page.mouse.move(firstCard.x + 50, firstCard.y + 50);
    await page.mouse.down();
    await page.mouse.move(secondCard.x + secondCard.width - 30, firstCard.y + 100, { steps: 8 });
    await expect(page.getByTestId("image-selection-marquee")).toBeVisible();
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 3 ảnh");
    await page.screenshot({ path: "/tmp/bulk-select-marquee.png", animations: "disabled" });
    await page.mouse.up();
    await page.keyboard.up("Control");
    await expect(page.getByTestId("image-selection-marquee")).toHaveCount(0);
    await page.mouse.move(secondCard.x + secondCard.width - 30, firstCard.y + 100);
    await page.mouse.down();
    await page.mouse.move(firstCard.x + 50, firstCard.y + 50, { steps: 8 });
    await page.mouse.up();
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 2 ảnh");
    await expect(page.locator(".hub-image-inspector")).toHaveCount(0);
    await page.getByTestId("image-selection-clear").click();
    await page.getByTestId(`image-card-${ordered[0]}`).locator(".dataset-image-preview").click();
    await expect(page.locator(".hub-image-inspector")).toBeVisible();
    await page.locator(".hub-image-inspector").getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTestId("viewer-mode-table").click();
    await page.getByTestId("image-select-visible").click();
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 3 ảnh");
    await page.getByTestId(`image-select-${hashes[2]}`).click();
    await page.getByTestId("viewer-mode-grid").click();
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 2 ảnh");
    await page.getByTestId("images-remove").click();
    await expect(page.getByTestId("image-remove-no-version")).toBeVisible();
    await page.getByTestId("workspace-update-cancel").click();
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 2 ảnh");
    await page.getByTestId("viewer-label-status").selectOption("unlabeled");
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 0 ảnh");
    await expect(page.getByTestId(`image-select-${hashes[0]}`)).toHaveCount(0);
    await page.getByTestId("image-select-visible").click();
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 1 ảnh");
    await page.getByTestId("image-selection-clear").click();
    await page.getByTestId("viewer-label-status").selectOption("");

    const tasks: { task_id: number }[] = await (await checked(await page.request.post(`${root}/cvat/provision`, {
      headers, data: { task: "object-detection", labels: ["object"], capacity: 10 }, timeout: 120_000,
    }), 201)).json();
    expect(tasks).toHaveLength(1);
    const task = tasks[0].task_id;
    await waitForSync(task);
    const jobs: { results: { id: number; assignee: { id: number } | null }[] } = await (await checked(await page.request.get(
      `${auth.base_url}/api/jobs?task_id=${task}`, { headers }), 200)).json();
    const sourceMeta: { frames: { name: string }[] } = await (await checked(await page.request.get(
      `${auth.base_url}/api/tasks/${task}/data/meta`, { headers }), 200)).json();
    const retainedFrame = sourceMeta.frames.findIndex(frame => frame.name.includes(hashes[2]));
    expect(retainedFrame).toBeGreaterThanOrEqual(0);
    const issue: { id: number } = await (await checked(await page.request.post(
      `${auth.base_url}/api/issues`, { headers, data: { job: jobs.results[0].id, frame: retainedFrame,
        position: [2, 2, 15, 15], message: "Keep this image issue during task replacement" } }), 201)).json();
    const comments: { results: { id: number; message: string }[] } = await (await checked(await page.request.get(
      `${auth.base_url}/api/comments?issue_id=${issue.id}`, { headers }), 200)).json();
    const native = `${auth.base_url}/api/jobs/${jobs.results[0].id}/annotations`;
    const initial: { shapes: { frame: number; type: string; points: number[]; attributes: { spec_id: number; value: string }[] }[] } =
      await (await checked(await page.request.get(native, { headers }), 200)).json();
    expect(initial.shapes).toHaveLength(2);
    const frozen: { member_count: number } = await (await checked(await page.request.post(`${hub}/versions`, { headers, data: {
      dataset_id: id, dataset_name: `bulk-delete-${id}`, dataset_version: "before-cleanup", created_by: "bulk-delete-test",
      selector: { dataset_id: id }, split: { train: 100, val: 0, test: 0 },
    }, timeout: 120_000 }), 201)).json();
    expect(frozen.member_count).toBe(3);
    await page.reload();
    await page.getByTestId(`image-select-${hashes[0]}`).click();
    await page.getByTestId("viewer-version").selectOption("before-cleanup");
    await expect(page.getByTestId("viewer-selection-bar")).toHaveCount(0);
    await expect(page.getByTestId(`image-select-${hashes[0]}`)).toHaveCount(0);
    await page.getByTestId("viewer-version").selectOption("live");
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 0 ảnh");
    for (const hash of hashes.slice(0, 2)) await page.getByTestId(`image-select-${hash}`).click();
    await page.screenshot({ path: "/tmp/bulk-delete-desktop.png", animations: "disabled" });
    await page.setViewportSize({ width: 375, height: 812 });
    await page.getByTestId("images-remove").click();
    await expect(page.getByTestId("image-remove-version-info")).toBeVisible();
    await expect(page.getByTestId("workspace-update-submit")).toHaveText("Xóa 2 ảnh");
    const bounds = await page.getByTestId("workspace-update-submit").boundingBox();
    if (!bounds) throw new Error("Removal requires a visible confirmation button");
    expect(bounds.x).toBeGreaterThanOrEqual(0); expect(bounds.x + bounds.width).toBeLessThanOrEqual(375);
    expect(bounds.y + bounds.height).toBeLessThanOrEqual(812);
    await page.screenshot({ path: "/tmp/bulk-delete-mobile.png", animations: "disabled" });
    const deleting = page.waitForResponse(response => response.url() === `${root}/workspace/updates` && response.request().method() === "POST");
    await page.getByTestId("workspace-update-submit").click();
    const removed = await deleting;
    expect(removed.status(), await removed.text()).toBe(200);
    const submitted: { remove_hashes: string[] } = removed.request().postDataJSON();
    expect(submitted.remove_hashes.sort()).toEqual(hashes.slice(0, 2).sort());
    await expect(page.getByTestId("workspace-update-dialog")).toHaveCount(0);
    await expect(page.getByTestId("image-selection-count")).toHaveText("Đã chọn 0 ảnh");
    for (const hash of hashes.slice(0, 2)) await expect(page.getByTestId(`image-select-${hash}`)).toHaveCount(0);
    await expect(page.getByTestId(`image-select-${hashes[2]}`)).toBeVisible();
    const compacted: { task_id: number }[] = await (await checked(await page.request.get(`${root}/cvat/tasks`, { headers }), 200)).json();
    expect(compacted).toHaveLength(1);
    const compactTask = compacted[0].task_id;
    expect(compactTask).not.toBe(task);
    expect((await page.request.get(`${auth.base_url}/api/tasks/${task}`, { headers })).status()).toBe(404);
    const compactJobs: { results: { id: number; frame_count: number; assignee: { id: number } | null }[] } = await (await checked(await page.request.get(
      `${auth.base_url}/api/jobs?task_id=${compactTask}`, { headers }), 200)).json();
    expect(compactJobs.results).toHaveLength(1);
    expect(compactJobs.results[0].frame_count).toBe(1);
    expect(compactJobs.results[0].assignee?.id).toBe(jobs.results[0].assignee?.id);
    const movedIssue: { id: number; job: number; frame: number } = await (await checked(
      await page.request.get(`${auth.base_url}/api/issues/${issue.id}`, { headers }), 200)).json();
    expect(movedIssue.job).toBe(compactJobs.results[0].id);
    expect(movedIssue.frame).toBe(0);
    const movedComments: typeof comments = await (await checked(await page.request.get(
      `${auth.base_url}/api/comments?issue_id=${issue.id}`, { headers }), 200)).json();
    expect(movedComments.results.map(({ id: identifier, message }) => ({ id: identifier, message })))
      .toEqual(comments.results.map(({ id: identifier, message }) => ({ id: identifier, message })));
    const remaining: { shapes: object[] } = await (await checked(await page.request.get(
      `${auth.base_url}/api/jobs/${compactJobs.results[0].id}/annotations`, { headers }), 200)).json();
    expect(remaining.shapes).toHaveLength(0);
    const meta: { size: number; deleted_frames: number[]; frames: object[] } = await (await checked(await page.request.get(
      `${auth.base_url}/api/tasks/${compactTask}/data/meta`, { headers }), 200)).json();
    expect(meta.size).toBe(1);
    expect(meta.frames).toHaveLength(1);
    expect(meta.deleted_frames).toEqual([]);
    const members: { member_count: number } = await (await checked(await page.request.get(
      `${root}/versions/before-cleanup/members`, { headers }), 200)).json();
    expect(members.member_count).toBe(3);
    await waitForSync(compactTask);
    const working: { generation: number } = await (await checked(await page.request.get(`${root}/working-state`, { headers }), 200)).json();
    await checked(await page.request.post(`${root}/versions/before-cleanup/revert`, { headers,
      data: { expected_generation: working.generation, confirm_version: "before-cleanup" }, timeout: 120_000,
    }), 200);
    const restoredTasks: { task_id: number }[] = await (await checked(await page.request.get(`${root}/cvat/tasks`, { headers }), 200)).json();
    expect(restoredTasks).toHaveLength(1);
    const restoredTask = restoredTasks[0].task_id;
    expect(restoredTask).not.toBe(compactTask);
    await waitForSync(restoredTask);
    const restoredJobs: { results: { id: number; frame_count: number }[] } = await (await checked(await page.request.get(
      `${auth.base_url}/api/jobs?task_id=${restoredTask}`, { headers }), 200)).json();
    expect(restoredJobs.results[0].frame_count).toBe(3);
    const restored: typeof initial = await (await checked(await page.request.get(
      `${auth.base_url}/api/jobs/${restoredJobs.results[0].id}/annotations`, { headers }), 200)).json();
    expect(restored.shapes.map(({ frame, type, points, attributes }) => ({ frame, type, points, attributes })))
      .toEqual(initial.shapes.map(({ frame, type, points, attributes }) => ({ frame, type, points, attributes })));
    await page.reload();
    for (const hash of hashes) await expect(page.getByTestId(`image-select-${hash}`)).toBeVisible();
    const restoredState: { generation: number } = await (await checked(await page.request.get(`${root}/working-state`, { headers }), 200)).json();
    const removeAll = { update_id: randomUUID(), expected_generation: restoredState.generation,
      remove_hashes: hashes, annotation_set_ids: [] };
    await checked(await page.request.post(`${root}/workspace/updates`, { headers, data: removeAll, timeout: 120_000 }), 200);
    expect(await (await checked(await page.request.get(`${root}/cvat/tasks`, { headers }), 200)).json()).toEqual([]);
    expect((await page.request.get(`${auth.base_url}/api/tasks/${restoredTask}`, { headers })).status()).toBe(404);
    await checked(await page.request.post(`${root}/workspace/updates`, { headers, data: removeAll, timeout: 120_000 }), 200);
    const emptyState: { generation: number } = await (await checked(await page.request.get(`${root}/working-state`, { headers }), 200)).json();
    await checked(await page.request.post(`${root}/versions/before-cleanup/revert`, { headers,
      data: { expected_generation: emptyState.generation, confirm_version: "before-cleanup" }, timeout: 120_000 }), 200);
    const finalTasks: { task_id: number }[] = await (await checked(await page.request.get(`${root}/cvat/tasks`, { headers }), 200)).json();
    expect(finalTasks).toHaveLength(1);
    const finalMeta: { size: number; deleted_frames: number[] } = await (await checked(await page.request.get(
      `${auth.base_url}/api/tasks/${finalTasks[0].task_id}/data/meta`, { headers }), 200)).json();
    expect(finalMeta.size).toBe(3);
    expect(finalMeta.deleted_frames).toEqual([]);
    expect(errors).toEqual([]);
  } finally {
    await checked(await page.request.delete(root, { headers, timeout: 120_000 }), 204);
  }
});
