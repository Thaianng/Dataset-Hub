import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test, expect, type Page } from "@playwright/test";

async function moveFirstShape(page: Page): Promise<void> {
  const shape = page.locator("#cvat_canvas_shape_1");
  await expect(shape).toBeVisible();
  await shape.hover();
  const bounds = await shape.boundingBox();
  if (!bounds) throw new Error("The restored CVAT shape has no bounding box");
  const x = bounds.x + bounds.width / 2;
  const y = bounds.y + bounds.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 20, y + 12, { steps: 10 });
  await page.mouse.up();
}

test("fixed S3 storage serves the native annotation canvas", async ({ page }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Creates a temporary dataset on the dev object store");
  test.setTimeout(180_000);
  page.setDefaultTimeout(30_000);
  const credentials: { username: string; password: string } = JSON.parse(
    readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"),
  );
  const loginPage = await page.goto("/auth/login?next=/datasets");
  expect(loginPage?.status()).toBe(200);
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("CVAT login did not issue a CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value };
  const hub = "/api/dataset-hub/v1";
  const datasetId = randomUUID();
  const created = await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: datasetId, slug: `cloud-browser-${datasetId}`, pretty_name: "Cloud browser test",
  } });
  expect(created.status()).toBe(201);
  try {
    const uploaded = await page.request.post(`${hub}/uploads/direct`, { headers, multipart: {
      dataset_id: datasetId, source_system: "cloud-browser", expand_archives: "false",
      files: { name: "page.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAFAAAAA8CAIAAAB+RarbAAAAY0lEQVR4nO3PQRHAIADAMOCNR5yhdS62uy5R0M597viT9XXA2wzXGa4zXGe4znCd4TrDdYbrDNcZrjNcZ7jOcJ3hOsN1husM1xmuM1xnuM5wneE6w3WG6wzXGa4zXGe4znDdA+9tAYGV1vKTAAAAAElFTkSuQmCC", "base64") },
    } });
    expect(uploaded.status()).toBe(200);
    const landing: { items: { landing_key: string; original_name: string }[] } = await uploaded.json();
    const committed = await page.request.post(`${hub}/ingest/commit`, { headers, data: {
      batch_id: randomUUID(), dataset_id: datasetId, source_system: "cloud-browser",
      items: landing.items.map(({ landing_key, original_name }) => ({ landing_key, original_name })),
    } });
    expect(committed.status()).toBe(200);
    const imageHash = (await committed.json()).items[0].content_sha256 as string;
    const provisioned = await page.request.post(`${hub}/datasets/${datasetId}/cvat/provision`, {
      headers, data: { task: "object-detection", labels: ["object", "header"], capacity: 10 }, timeout: 90_000,
    });
    expect(provisioned.status()).toBe(201);
    const tasks: { task_id: number; project_id: number; ready: boolean }[] = await provisioned.json();
    expect(tasks).toHaveLength(1);
    expect(tasks[0].ready).toBe(true);
    const taskId = tasks[0].task_id;
    const detail = await page.request.get(`/api/tasks/${taskId}`);
    expect((await detail.json()).data_cloud_storage_id).toBeGreaterThan(0);
    await page.goto(`/datasets/${datasetId}?tab=labeling`);
    await expect(page.getByTestId("cvat-open-project")).toHaveAttribute("href", `/projects/${tasks[0].project_id}`);
    await page.getByTestId("cvat-open-project").click();
    await expect(page).toHaveURL((url) => url.pathname === `/projects/${tasks[0].project_id}`);
    await expect(page.locator(`a[href="/tasks/${taskId}"]`).first()).toBeVisible();
    await page.goto(`/tasks/${taskId}`);
    await expect(page.locator('a[href^="/cloudstorages"]')).toHaveCount(0);
    const jobs = await page.request.get(`/api/jobs?task_id=${taskId}`);
    const results: { results: { id: number }[] } = await jobs.json();
    const chunk = page.waitForResponse((response) => new URL(response.url()).pathname === `/api/jobs/${results.results[0].id}/data` && response.url().includes("type=chunk"));
    await page.locator(`a[href="/tasks/${taskId}/jobs/${results.results[0].id}"]`).click();
    expect((await chunk).ok()).toBe(true);
    await expect(page.locator("#cvat_canvas_content")).toBeVisible();
    const syncBadge = page.getByTestId(`cvat-sync-${taskId}`);
    await expect(syncBadge).toContainText("Đã đồng bộ", { timeout: 60_000 });
    const badgeBounds = await syncBadge.boundingBox();
    expect(badgeBounds).not.toBeNull();
    expect(badgeBounds!.height).toBeLessThanOrEqual(26);
    expect(badgeBounds!.width).toBeLessThan(160);
    await syncBadge.focus();
    await expect(page.locator(".ant-tooltip-inner[role=tooltip]")).toContainText("job đã duyệt");
    await syncBadge.blur();
    await page.screenshot({ path: "../../../.state/cvat-cloud-canvas.png", fullPage: true });
    const definitions = await page.request.get(`/api/labels?task_id=${taskId}`);
    const labelDefinitions: { id: number; name: string }[] = (await definitions.json()).results;
    const labelId = labelDefinitions.find((label) => label.name === "object")!.id;
    const headerLabelId = labelDefinitions.find((label) => label.name === "header")!.id;
    const createdShapes = await page.request.patch(`/api/tasks/${taskId}/annotations?action=create`, { headers, data: {
      version: 0, tags: [], tracks: [], shapes: [{ type: "rectangle", frame: 0, label_id: labelId,
        points: [5, 5, 25, 25], attributes: [], occluded: false, outside: false, z_order: 0, rotation: 0, group: 0 }],
    } });
    expect(createdShapes.status()).toBe(200);
    await page.goto(`/datasets/${datasetId}?tab=versions`);
    await page.getByTestId("dataset-freeze-open").click();
    await expect(page.getByTestId("cvat-version-preview")).toContainText("1 ảnh trong job chưa duyệt");
    await page.locator("#freeze-version-name").click();
    await page.locator("#freeze-version-name").pressSequentially("browser-draft-v0");
    await expect(page.locator("#freeze-version-name")).toHaveValue("browser-draft-v0");
    await page.locator("#freeze-train").click();
    await page.locator("#freeze-train").fill("80");
    await expect(page.getByTestId("cvat-freeze-version")).toBeEnabled();
    await page.screenshot({ path: "../../../.state/freeze-input-fixed.png" });
    const draftResponse = page.waitForResponse((response) => new URL(response.url()).pathname === `${hub}/versions` && response.request().method() === "POST");
    await page.getByTestId("cvat-freeze-version").click();
    const draft = await draftResponse;
    expect(draft.status()).toBe(201);
    expect((await draft.json()).pending_annotation_sets).toBeGreaterThan(0);
    await expect(page.getByTestId("version-card-browser-draft-v0")).toContainText("Có nhãn chưa duyệt lúc chốt");
    await page.getByTestId("dataset-freeze-open").click();
    const approved = await page.request.patch(`/api/jobs/${results.results[0].id}`, {
      headers, data: { stage: "acceptance", state: "completed" },
    });
    expect(approved.status()).toBe(200);
    await page.locator("#freeze-version-name").click();
    await page.locator("#freeze-version-name").pressSequentially("browser-reviewed-v1");
    await expect(page.getByTestId("cvat-version-preview")).toContainText("0 ảnh trong job chưa duyệt", { timeout: 60_000 });
    await expect(page.getByTestId("cvat-freeze-version")).toBeEnabled();
    const frozen = page.waitForResponse((response) => new URL(response.url()).pathname === `${hub}/versions` && response.request().method() === "POST");
    await page.getByTestId("cvat-freeze-version").click();
    expect((await frozen).status()).toBe(201);
    const version = "browser-reviewed-v1";
    const card = page.getByTestId(`version-card-${version}`);
    await expect(card).toContainText("Chờ duyệt");
    await expect(page.getByTestId(`version-train-${version}`)).toBeDisabled();
    await page.getByTestId("hub-notifications-bell").click();
    const notification = page.getByTestId(`hub-notification-${datasetId}-${version}`);
    await expect(notification).toBeVisible();
    await expect(page.getByTestId("hub-notifications-panel")).toHaveCSS("width", "400px");
    await expect(page.getByTestId("hub-notifications-bell").locator(".anticon-bell")).toHaveCSS("font-size", "22px");
    await expect(page.getByTestId("hub-notifications-bell").locator(".anticon-bell")).toHaveCSS("color", "rgb(255, 255, 255)");
    await page.screenshot({ path: "../../../.state/review-notifications.png", animations: "disabled" });
    await notification.click();
    await expect(page).toHaveURL(new RegExp(`review=${version}`));
    await expect(card).toHaveClass(/selected/);
    await page.getByTestId(`version-approve-${version}`).click();
    await page.getByTestId(`version-review-note-${encodeURIComponent(version)}`).fill("Browser approval check");
    await page.getByTestId("version-review-confirm").click();
    await expect(card).toContainText("Được dùng cho train");
    await page.getByTestId("hub-notifications-bell").click();
    await expect(notification).toHaveCount(0);
    await expect(page.getByTestId(`hub-notification-${datasetId}-browser-draft-v0`)).toBeVisible();
    await page.getByTestId("hub-notifications-bell").click();
    await expect(page.getByTestId(`version-train-${version}`)).toBeEnabled();
    await page.screenshot({ path: "../../../.state/version-release-approved.png", fullPage: true });
    await page.getByTestId(`version-train-${version}`).click();
    await expect(page.getByTestId("version-training-code")).toContainText("release.raise_for_status()");
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTestId(`version-reject-${version}`).click();
    await expect(page.getByTestId("version-review-confirm")).toBeDisabled();
    await page.getByTestId(`version-review-note-${encodeURIComponent(version)}`).fill("Withdraw browser test release");
    await page.getByTestId("version-review-confirm").click();
    await expect(card).toContainText("Không phát hành");
    await expect(page.getByTestId(`version-train-${version}`)).toBeDisabled();
    const saved = await page.request.get(`/api/tasks/${taskId}/annotations`);
    const savedData = await saved.json();
    const changed = await page.request.patch(`/api/tasks/${taskId}/annotations?action=update`, { headers, data: {
      ...savedData, shapes: savedData.shapes.map((shape: { points: number[] }) => ({ ...shape, points: [10, 10, 30, 30] })),
    } });
    expect(changed.status()).toBe(200);
    const inspectPath = `${hub}/datasets/${datasetId}/workspace/images/${imageHash}`;
    await expect.poll(async () => {
      const response = await page.request.post(inspectPath, { headers, data: { version: null, revision: null, history_cursor: null } });
      expect(response.status()).toBe(200);
      return (await response.json()).labels[0]?.label.annotations[0]?.bbox[0];
    }, { timeout: 30_000 }).toBe(10);
    await page.getByTestId("dataset-tab-viewer").click();
    await expect(page.getByTestId("dataset-tab-labeling")).toHaveCount(0);
    await page.getByTestId("viewer-mode-table").click();
    await page.getByTestId(`image-open-${imageHash}`).click();
    await expect(page.getByTestId("image-overlay-0")).toBeVisible();
    await page.getByTestId("image-zoom-in").click();
    await expect(page.locator(".hub-image-zoom")).toContainText("150%");
    await page.getByTestId("image-zoom-fit").click();
    await page.getByTestId("image-object-0").click();
    await expect(page.getByTestId("image-overlay-0")).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("image-object-details")).toContainText("x 10");
    const originalColor = await page.getByTestId("image-overlay-0").locator("rect").evaluate((element) => getComputedStyle(element).stroke);
    await page.getByTestId("image-label-opacity").fill("65");
    await expect(page.getByTestId("image-overlay-0").locator("rect")).toHaveCSS("fill-opacity", "0.65");
    await page.getByTestId("image-label-opacity").fill("0");
    await expect(page.getByTestId("image-overlay-0").locator("rect")).toHaveCSS("fill-opacity", "0");
    await page.getByTestId("image-label-opacity").fill("12");
    const editAgain = await (await page.request.get(`/api/tasks/${taskId}/annotations`)).json();
    expect((await page.request.patch(`/api/tasks/${taskId}/annotations?action=update`, { headers, data: {
      ...editAgain, shapes: editAgain.shapes.map((shape: { points: number[] }) => ({ ...shape, points: [12, 12, 32, 32] })),
    } })).status()).toBe(200);
    await expect(page.getByTestId("image-object-details")).toContainText("x 12", { timeout: 30_000 });
    const edit = page.getByTestId(`image-edit-${results.results[0].id}`);
    await expect(edit).toHaveAttribute("href", `/tasks/${taskId}/jobs/${results.results[0].id}?frame=0`);
    const editorPromise = page.waitForEvent("popup");
    await edit.click();
    const editor = await editorPromise;
    await expect(editor).toHaveURL(new RegExp(`/tasks/${taskId}/jobs/${results.results[0].id}\\?frame=0`));
    await expect(editor.locator("#cvat_canvas_content")).toBeVisible();
    await editor.close();
    await expect(page.getByTestId("image-tab-changes")).toHaveCount(0);
    await page.getByTestId("image-tab-history").click();
    await expect(edit).toHaveCount(0);
    await expect(page.getByTestId("image-history-after")).not.toHaveValue("");
    await expect(page.getByTestId("image-history-before")).not.toHaveValue("");
    await expect(page.getByTestId("image-change-0")).toContainText("Sửa");
    await expect(page.getByTestId("image-change-0")).toContainText("12, 12, 20, 20");
    await expect(page.getByTestId("image-comparison-canvases")).toBeVisible();
    await page.getByTestId("image-history-change-0").click();
    await expect(page.getByTestId("image-comparison-canvases").getByTestId("image-overlay-0").nth(0)).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("image-comparison-canvases").getByTestId("image-overlay-0").nth(1)).toHaveAttribute("aria-pressed", "true");
    const afterRevision = await page.getByTestId("image-history-after").inputValue();
    const beforeRevision = await page.getByTestId("image-history-before").inputValue();
    await page.getByTestId("image-history-swap").click();
    await expect(page.getByTestId("image-history-after")).toHaveValue(beforeRevision);
    await expect(page.getByTestId("image-history-before")).toHaveValue(afterRevision);
    await expect(page.getByTestId("image-change-0").locator(".hub-diff-before").first()).toContainText("12, 12, 20, 20");
    await page.getByTestId("image-history-before").selectOption("");
    await expect(page.getByTestId("image-comparison-canvases")).toHaveCount(0);
    await expect(page.getByTestId("image-overlay-0")).toBeVisible();
    await expect(page.getByTestId("image-history-counts")).toHaveCount(0);
    await page.getByTestId("image-history-before").selectOption(afterRevision);
    await expect(page.getByTestId("image-comparison-canvases")).toBeVisible();
    await page.screenshot({ path: "../../../.state/label-history-comparison.png", animations: "disabled" });
    await page.getByTestId("image-tab-labels").click();
    await expect(edit).toBeVisible();
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTestId("viewer-version").selectOption("browser-draft-v0");
    await page.getByTestId(`image-open-${imageHash}`).click();
    await page.getByTestId("image-object-0").click();
    await expect(page.getByTestId("image-object-details")).toContainText("x 5");
    await expect(edit).toHaveCount(0);
    await expect(page.getByTestId("image-view-version")).toHaveValue("browser-draft-v0");
    await expect(page.getByTestId("image-overlay-0").locator("rect")).toHaveCSS("stroke", originalColor);
    await page.getByTestId("image-view-version").selectOption("");
    await page.getByTestId("image-object-0").click();
    await expect(page.getByTestId("image-object-details")).toContainText("x 12");
    await expect(edit).toBeVisible();
    await page.getByTestId("image-view-version").selectOption("browser-reviewed-v1");
    await page.getByTestId("image-object-0").click();
    await expect(page.getByTestId("image-object-details")).toContainText("x 5");
    await expect(edit).toHaveCount(0);
    await page.screenshot({ path: "../../../.state/data-workspace-frozen.png", animations: "disabled" });
    await page.setViewportSize({ width: 1024, height: 800 });
    await page.screenshot({ path: "../../../.state/data-workspace-1024.png", animations: "disabled" });
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTestId("dataset-data-assignment").click();
    await expect(page.getByTestId("labeling-workspace")).toBeVisible();
    await page.getByTestId("dataset-data-files").click();
    await expect(page.getByTestId("viewer-version")).toHaveValue("live");
    const extraLabel = await page.request.patch(`/api/tasks/${taskId}/annotations?action=create`, { headers, data: {
      version: 0, tags: [], tracks: [], shapes: [{ type: "rectangle", frame: 0, label_id: headerLabelId,
        points: [40, 10, 60, 30], attributes: [], occluded: false, outside: false, z_order: 0, rotation: 0, group: 0 }],
    } });
    expect(extraLabel.status()).toBe(200);
    const currentFrozen = await page.request.post(`${hub}/versions`, { headers, data: {
      dataset_id: datasetId, dataset_name: `cloud-browser-${datasetId}`, dataset_version: "browser-changed-v2",
      created_by: "browser-test", selector: { dataset_id: datasetId },
    }, timeout: 120_000 });
    expect(currentFrozen.status()).toBe(201);
    await page.getByTestId(`image-open-${imageHash}`).click();
    await expect(page.getByTestId("image-overlay-1")).toBeVisible();
    const secondColor = await page.getByTestId("image-overlay-1").locator("rect").evaluate((element) => getComputedStyle(element).stroke);
    expect(secondColor).not.toBe(originalColor);
    await expect(page.getByTestId("image-object-1").locator(".hub-object-number")).toHaveCSS("color", secondColor);
    await page.screenshot({ path: "../../../.state/image-label-controls.png", animations: "disabled" });
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTestId("dataset-tab-versions").click();
    await page.getByTestId("version-select-browser-draft-v0").press("Space");
    await expect(page.getByTestId("version-select-browser-draft-v0")).toBeChecked();
    await page.getByTestId("version-select-browser-changed-v2").press("Space");
    await expect(page.getByTestId("version-select-browser-changed-v2")).toBeChecked();
    await page.getByTestId("version-compare-open").click();
    await expect(page.getByTestId(`version-diff-image-${imageHash}`)).toBeVisible();
    await expect(page.getByTestId("version-label-change-0")).toContainText("Sửa");
    await expect(page.getByTestId("version-label-change-counts")).toContainText("1 sửa");
    await expect(page.getByTestId("version-label-change-counts")).toContainText("+1 thêm");
    await expect(page.getByTestId("version-diff-canvases")).toBeVisible();
    await page.screenshot({ path: "../../../.state/version-diff-1024.png", animations: "disabled" });
    await page.getByTestId("version-diff-swap").click();
    await expect(page.getByTestId("version-label-change-0")).toContainText("12, 12, 20, 20 → 5, 5, 20, 20");
    await expect(page.getByTestId("version-label-change-counts")).toContainText("−1 xóa");
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTestId("version-revert-browser-draft-v0").click();
    await expect(page.getByTestId("version-revert-confirm")).toBeDisabled();
    await page.getByTestId("version-revert-name").click();
    await page.getByTestId("version-revert-name").pressSequentially("browser-draft-v0");
    await expect(page.getByTestId("version-revert-confirm")).toBeEnabled();
    await page.screenshot({ path: "../../../.state/version-revert-confirm.png", animations: "disabled" });
    const reverted = page.waitForResponse((response) => new URL(response.url()).pathname.endsWith("/versions/browser-draft-v0/revert") && response.request().method() === "POST");
    await page.getByTestId("version-revert-confirm").click();
    expect((await reverted).status()).toBe(200);
    await expect(page.getByTestId("viewer-version")).toHaveValue("live");
    await page.getByTestId(`image-open-${imageHash}`).click();
    await page.getByTestId("image-object-0").click();
    await expect(page.getByTestId("image-object-details")).toContainText("x 5");
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTestId("dataset-tab-versions").click();
    await expect(page.getByTestId("version-card-browser-changed-v2")).toBeVisible();
    await expect(page.getByTestId("working-base-version")).toContainText("browser-draft-v0");
    const jobAnnotationsPath = `/api/jobs/${results.results[0].id}/annotations`;
    const annotationsLoaded = page.waitForResponse((response) => new URL(response.url()).pathname === jobAnnotationsPath && response.request().method() === "GET");
    await page.goto(`/tasks/${taskId}/jobs/${results.results[0].id}`);
    const initialGeneration = (await annotationsLoaded).headers()["x-hub-generation"];
    expect(initialGeneration).toBe("1");
    await expect(page.locator("#cvat_canvas_content")).toBeVisible();
    await expect.poll(async () => {
      const response = await page.request.get(`${hub}/cvat/tasks/${taskId}/sync`);
      expect(response.status()).toBe(200);
      return (await response.json()).state;
    }, { timeout: 30_000 }).toBe("synced");
    const stateResponse = await page.request.get(`${hub}/datasets/${datasetId}/working-state`);
    const state = await stateResponse.json();
    const revertedAgain = await page.request.post(`${hub}/datasets/${datasetId}/versions/browser-draft-v0/revert`, {
      headers, data: { expected_generation: state.generation, confirm_version: "browser-draft-v0" }, timeout: 120_000,
    });
    expect(revertedAgain.status()).toBe(200);
    await moveFirstShape(page);
    const staleSave = page.waitForResponse((response) => new URL(response.url()).pathname === jobAnnotationsPath && ["PUT", "PATCH"].includes(response.request().method()));
    await page.keyboard.press("Control+s");
    const staleResponse = await staleSave;
    expect(staleResponse.request().headers()["x-hub-generation"]).toBe("1");
    expect(staleResponse.status()).toBe(409);
    const freshAnnotations = page.waitForResponse((response) => new URL(response.url()).pathname === jobAnnotationsPath && response.request().method() === "GET");
    await page.reload();
    expect((await freshAnnotations).headers()["x-hub-generation"]).toBe("2");
    await moveFirstShape(page);
    const freshSave = page.waitForResponse((response) => new URL(response.url()).pathname === jobAnnotationsPath && ["PUT", "PATCH"].includes(response.request().method()));
    await page.keyboard.press("Control+s");
    const freshResponse = await freshSave;
    expect(freshResponse.request().headers()["x-hub-generation"]).toBe("2");
    expect(freshResponse.status()).toBe(200);
    await expect.poll(async () => {
      const response = await page.request.get(`${hub}/cvat/tasks/${taskId}/sync`);
      expect(response.status()).toBe(200);
      return (await response.json()).state;
    }, { timeout: 30_000 }).toBe("synced");
  } finally {
    const deleted = await page.request.delete(`${hub}/datasets/${datasetId}`, { headers });
    expect(deleted.status()).toBe(204);
  }
});
