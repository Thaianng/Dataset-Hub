import { readFileSync } from "node:fs";
import { createHash, randomUUID } from "node:crypto";
import { test, expect } from "@playwright/test";
import type { VersionResponse, WorkingState } from "../../../cvat-ui/src/components/dataset-hub/api/types";

interface NativeShape {
  frame: number;
  type: string;
  points: number[];
  attributes: { spec_id: number; value: string }[];
}

interface NativeAnnotations {
  version: number;
  shapes: NativeShape[];
}

test("image deletion warns before the first version and frozen versions restore Hub and CVAT", async ({ page }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Uses a disposable live S3 dataset and CVAT task");
  test.setTimeout(240_000);
  page.setDefaultTimeout(30_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const credentials: { username: string; password: string } = JSON.parse(readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"));
  if (typeof credentials.username !== "string" || typeof credentials.password !== "string") throw new Error("Test credentials require username and password");
  const loginPage = await page.goto("/auth/login?next=/datasets");
  if (!loginPage) throw new Error("Login navigation requires an HTTP response");
  expect(loginPage.status(), await loginPage.text()).toBe(200);
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  const loggingIn = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/auth/login" && response.request().method() === "POST");
  await page.locator('button[type="submit"]').click();
  const login = await loggingIn;
  expect(login.ok()).toBe(true);
  const authentication: { key: string } = await login.json();
  if (typeof authentication.key !== "string" || !authentication.key) throw new Error("Native login requires an API token");
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Authenticated test session requires a CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value, Authorization: `Token ${authentication.key}`, Referer: page.url() };
  const hub = "/api/dataset-hub/v1";
  const datasetId = randomUUID();
  const root = `${hub}/datasets/${datasetId}`;
  async function waitForCVATSync(id: number): Promise<void> {
    await expect.poll(async () => {
      const sync = await page.request.get(`${hub}/cvat/tasks/${id}/sync`);
      expect(sync.ok()).toBe(true);
      const status: { state: string; error: string | null } = await sync.json();
      if (status.error) throw new Error(`CVAT synchronization failed: task=${id}, error=${status.error}`);
      return status.state;
    }, { timeout: 60_000 }).toBe("synced");
  }
  const created = await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: datasetId, slug: `image-revert-${datasetId}`, pretty_name: "Image revert integration",
  } });
  expect(created.status(), await created.text()).toBe(201);
  let taskId: number | null = null;
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  try {
    const images = await page.evaluate(() => ["#e24858", "#188795"].map((color) => {
      const canvas = document.createElement("canvas");
      canvas.width = 80; canvas.height = 60;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("Image fixture requires a 2D canvas context");
      context.fillStyle = color; context.fillRect(0, 0, 80, 60);
      return canvas.toDataURL("image/png").split(",")[1];
    }));
    const buffers = images.map((value) => Buffer.from(value, "base64"));
    const hashes = buffers.map((buffer) => createHash("sha256").update(buffer).digest("hex"));
    const originalText = "<table><tr><td>Nội dung cần khôi phục</td></tr></table>";
    await page.goto(`/datasets/${datasetId}?tab=viewer`);
    await page.getByTestId("workspace-update-open").click();
    await page.getByTestId("workspace-update-images").setInputFiles(buffers.map((buffer, index) => ({ name: `page-${index}.png`, mimeType: "image/png", buffer })));
    await page.getByTestId("workspace-update-labels").setInputFiles({ name: "labels.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({
      images: buffers.map((buffer, index) => ({ id: index + 1, file_name: `page-${index}.png`, width: 80, height: 60 })),
      categories: [{ id: 1, name: "object" }],
      annotations: buffers.map((buffer, index) => ({ id: index + 1, image_id: index + 1, category_id: 1,
        bbox: [5, 5, 20, 20], area: 400, iscrowd: 0, text: index === 0 ? originalText : "Trang thứ hai" })),
    })) });
    const updating = page.waitForResponse((response) => new URL(response.url()).pathname === `${root}/workspace/updates` && response.request().method() === "POST");
    await page.getByTestId("workspace-update-submit").click();
    const updated = await updating;
    expect(updated.status(), await updated.text()).toBe(200);
    await expect(page.getByTestId("workspace-update-dialog")).toHaveCount(0);
    await page.getByTestId("viewer-mode-table").click();
    await page.getByTestId(`image-open-${hashes[0]}`).click();
    await page.getByTestId("image-remove").click();
    await expect(page.getByTestId("image-remove-no-version")).toBeVisible();
    await expect(page.getByTestId("image-remove-open-versions")).toHaveAttribute("href", `/datasets/${datasetId}?tab=versions`);
    await expect(page.getByTestId("workspace-update-submit")).toBeEnabled();
    await page.screenshot({ path: "../../../.state/image-remove-no-version.png", animations: "disabled" });
    await page.setViewportSize({ width: 375, height: 812 });
    const bounds = await page.getByTestId("workspace-update-dialog").boundingBox();
    if (!bounds) throw new Error("Image removal dialog requires visible bounds");
    expect(bounds.x).toBeGreaterThanOrEqual(0);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(375);
    const submitBounds = await page.getByTestId("workspace-update-submit").boundingBox();
    if (!submitBounds) throw new Error("Image removal confirmation requires visible bounds");
    expect(submitBounds.y + submitBounds.height).toBeLessThanOrEqual(812);
    await page.screenshot({ path: "../../../.state/image-remove-no-version-mobile.png", animations: "disabled" });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByTestId("workspace-update-dialog").getByRole("button", { name: "Close", exact: true }).click();
    await page.locator(".hub-image-inspector").getByRole("button", { name: "Close", exact: true }).click();

    const provisioning = await page.request.post(`${root}/cvat/provision`, { headers,
      data: { task: "object-detection", labels: ["object"], capacity: 10 }, timeout: 120_000 });
    expect(provisioning.status(), await provisioning.text()).toBe(201);
    const tasks: { task_id: number }[] = await provisioning.json();
    if (!Array.isArray(tasks) || !tasks.length || !Number.isInteger(tasks[0].task_id)) throw new Error("CVAT provision requires an integer task ID");
    taskId = tasks[0].task_id;
    const jobs = await page.request.get(`/api/jobs?task_id=${taskId}`);
    expect(jobs.ok()).toBe(true);
    const jobList: { results: { id: number }[] } = await jobs.json();
    if (!Array.isArray(jobList.results) || !jobList.results.length || !Number.isInteger(jobList.results[0].id)) throw new Error("CVAT task requires an integer annotation job ID");
    const jobId = jobList.results[0].id;
    const nativePath = `/api/jobs/${jobId}/annotations`;
    const initialNative = await page.request.get(nativePath);
    expect(initialNative.ok()).toBe(true);
    const initial: NativeAnnotations = await initialNative.json();
    expect(initial.shapes).toHaveLength(2);
    const removedShape = initial.shapes.find((shape) => shape.attributes.some((attribute) => attribute.value === originalText));
    if (!removedShape) throw new Error("Native annotation must contain the first image's original HTML label");
    await waitForCVATSync(taskId);

    await page.getByTestId("dataset-tab-versions").click();
    await page.getByTestId("dataset-freeze-open").click();
    await page.locator("#freeze-version-name").fill("before-delete");
    const freezing = page.waitForResponse((response) => new URL(response.url()).pathname === `${hub}/versions` && response.request().method() === "POST");
    await page.getByTestId("cvat-freeze-version").click();
    const frozen = await freezing;
    expect(frozen.status(), await frozen.text()).toBe(201);
    const first: VersionResponse = await frozen.json();
    expect(first.member_count).toBe(2);
    await expect(page.getByTestId("version-card-before-delete")).toBeVisible();
    await page.goto(`/datasets/${datasetId}?tab=viewer`);
    await page.getByTestId("viewer-mode-table").click();
    await page.getByTestId(`image-open-${hashes[0]}`).click();
    await page.getByTestId("image-remove").click();
    await expect(page.getByTestId("image-remove-version-info")).toBeVisible();
    await expect(page.getByTestId("image-remove-no-version")).toHaveCount(0);
    const deleting = page.waitForResponse((response) => new URL(response.url()).pathname === `${root}/workspace/updates` && response.request().method() === "POST");
    await page.getByTestId("workspace-update-submit").click();
    const deleted = await deleting;
    expect(deleted.status(), await deleted.text()).toBe(200);
    const afterDelete: WorkingState = await deleted.json();
    await expect(page.getByTestId(`image-open-${hashes[0]}`)).toHaveCount(0);
    await expect(page.getByTestId(`image-open-${hashes[1]}`)).toBeVisible();
    const nativeDeleted = await page.request.get(nativePath);
    expect(nativeDeleted.ok()).toBe(true);
    const remaining: NativeAnnotations = await nativeDeleted.json();
    expect(remaining.shapes).toHaveLength(1);
    const deletedMeta = await page.request.get(`/api/tasks/${taskId}/data/meta`);
    expect(deletedMeta.ok()).toBe(true);
    expect((await deletedMeta.json()).deleted_frames).toEqual([removedShape.frame]);
    await waitForCVATSync(taskId);
    const secondFreeze = await page.request.post(`${hub}/versions`, { headers, data: {
      dataset_id: datasetId, dataset_name: `image-revert-${datasetId}`, dataset_version: "after-delete",
      created_by: "test", selector: { dataset_id: datasetId }, split: { train: 100, val: 0, test: 0 },
    }, timeout: 120_000 });
    expect(secondFreeze.status(), await secondFreeze.text()).toBe(201);
    const second: VersionResponse = await secondFreeze.json();
    expect(second.member_count).toBe(1);

    await page.getByTestId("dataset-tab-versions").click();
    await page.getByTestId("version-revert-before-delete").click();
    await expect(page.getByTestId("version-revert-confirm")).toBeDisabled();
    await page.getByTestId("version-revert-name").fill("incorrect-version");
    await expect(page.getByTestId("version-revert-confirm")).toBeDisabled();
    await page.getByTestId("version-revert-name").fill("before-delete");
    const restoring = page.waitForResponse((response) => new URL(response.url()).pathname === `${root}/versions/before-delete/revert` && response.request().method() === "POST");
    await page.getByTestId("version-revert-confirm").click();
    const restoredResponse = await restoring;
    expect(restoredResponse.status(), await restoredResponse.text()).toBe(200);
    const restored: WorkingState = await restoredResponse.json();
    expect(restored).toEqual({ base_version: "before-delete", reverting_to: null, generation: afterDelete.generation + 1 });
    await expect(page.getByTestId("viewer-version")).toHaveValue("live");
    await page.getByTestId(`image-open-${hashes[0]}`).click();
    await page.getByTestId("infer-block-0").click();
    await expect(page.getByTestId("infer-block-0").locator(".infer-block-content")).toContainText("Nội dung cần khôi phục");
    await page.locator(".hub-image-inspector").getByRole("button", { name: "Close", exact: true }).click();
    for (const version of ["after-delete", "before-delete"]) {
      await waitForCVATSync(taskId);
      await page.getByTestId("dataset-tab-versions").click();
      await page.getByTestId(`version-revert-${version}`).click();
      await page.getByTestId("version-revert-name").fill(version);
      const reverting = page.waitForResponse((response) => new URL(response.url()).pathname === `${root}/versions/${version}/revert` && response.request().method() === "POST");
      await page.getByTestId("version-revert-confirm").click();
      const reverted = await reverting;
      expect(reverted.status(), await reverted.text()).toBe(200);
      await expect(page.getByTestId("viewer-version")).toHaveValue("live");
      await expect(page.getByTestId(`image-open-${hashes[0]}`)).toHaveCount(version === "after-delete" ? 0 : 1);
    }
    await waitForCVATSync(taskId);
    const nativeRestored = await page.request.get(nativePath);
    expect(nativeRestored.ok()).toBe(true);
    const recovered: NativeAnnotations = await nativeRestored.json();
    expect(recovered.shapes.map(({ frame, type, points, attributes }) => ({ frame, type, points, attributes })).sort((a, b) => a.frame - b.frame))
      .toEqual(initial.shapes.map(({ frame, type, points, attributes }) => ({ frame, type, points, attributes })).sort((a, b) => a.frame - b.frame));
    const restoredMeta = await page.request.get(`/api/tasks/${taskId}/data/meta`);
    expect(restoredMeta.ok()).toBe(true);
    expect((await restoredMeta.json()).deleted_frames).toEqual([]);
    const difference = await page.request.post(`${root}/versions/diff`, { headers,
      data: { before: "before-delete", after: null, offset: 0, limit: 60 }, timeout: 120_000 });
    expect(difference.status(), await difference.text()).toBe(200);
    expect((await difference.json()).items).toEqual([]);
    const versions = await page.request.get(`${root}/versions`);
    expect(versions.ok()).toBe(true);
    const releases: VersionResponse[] = await versions.json();
    expect(releases.map(({ dataset_version, member_count, content_digest }) => ({ dataset_version, member_count, content_digest })).sort((a, b) => a.dataset_version.localeCompare(b.dataset_version)))
      .toEqual([first, second].map(({ dataset_version, member_count, content_digest }) => ({ dataset_version, member_count, content_digest })).sort((a, b) => a.dataset_version.localeCompare(b.dataset_version)));
    const staleRevert = await page.request.post(`${root}/versions/before-delete/revert`, { headers,
      data: { expected_generation: afterDelete.generation, confirm_version: "before-delete" } });
    expect(staleRevert.status(), await staleRevert.text()).toBe(409);
    const staleSave = await page.request.patch(`${nativePath}?action=update`, {
      headers: { ...headers, "X-Hub-Generation": String(afterDelete.generation) }, data: recovered,
    });
    expect(staleSave.status(), await staleSave.text()).toBe(409);
    const generation = nativeRestored.headers()["x-hub-generation"];
    if (!generation) throw new Error("Restored native annotations require X-Hub-Generation");
    const saved = await page.request.patch(`${nativePath}?action=update`, { headers: { ...headers, "X-Hub-Generation": generation }, data: recovered });
    expect(saved.status(), await saved.text()).toBe(200);
    expect(errors).toEqual([]);
  } finally {
    if (taskId !== null) await waitForCVATSync(taskId);
    for (let attempt = 0; attempt < 10; attempt++) {
      const removed = await page.request.delete(root, { headers });
      if (removed.status() === 204) break;
      const body = await removed.text();
      if (removed.status() !== 409 || !body.includes("active annotation or version operation") || attempt === 9) {
        throw new Error(`Test dataset cleanup failed: dataset=${datasetId}, status=${removed.status()}, body=${body}`);
      }
      console.warn("Waiting for version operation before test cleanup", { datasetId, attempt, body });
      await page.waitForTimeout(1000);
    }
  }
});
