import { readFileSync } from "node:fs";
import { randomUUID, createHash } from "node:crypto";
import { test, expect } from "@playwright/test";

test("working dataset uploads images and labels, compares and removes images", async ({ page }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Uses isolated dev S3 dataset");
  test.setTimeout(180_000);
  page.setDefaultTimeout(30_000);
  const credentials: { username: string; password: string } = JSON.parse(readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Missing authenticated CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value };
  const hub = "/api/dataset-hub/v1";
  const datasetId = randomUUID();
  expect((await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: datasetId, slug: `workspace-browser-${datasetId}`, pretty_name: "Workspace browser",
  } })).status()).toBe(201);
  const buffer = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAFAAAAA8CAIAAAB+RarbAAAAY0lEQVR4nO3PQRHAIADAMOCNR5yhdS62uy5R0M597viT9XXA2wzXGa4zXGe4znCd4TrDdYbrDNcZrjNcZ7jOcJ3hOsN1husM1xmuM1xnuM5wneE6w3WG6wzXGa4zXGe4znDdA+9tAYGV1vKTAAAAAElFTkSuQmCC", "base64");
  const digest = createHash("sha256").update(buffer).digest("hex");
  try {
    await page.goto(`/datasets/${datasetId}?tab=viewer`);
    await page.getByTestId("workspace-update-open").click();
    await expect(page.getByTestId("workspace-update-images")).toBeVisible();
    await page.screenshot({ path: "../../../.state/workspace-update-dialog.png", animations: "disabled" });
    const viewport = page.viewportSize();
    if (!viewport) throw new Error("Browser viewport is not configured");
    await page.setViewportSize({ width: 375, height: 812 });
    const dialogBounds = await page.locator(".hub-workspace-update-dialog.ant-modal").boundingBox();
    if (!dialogBounds) throw new Error("Update dialog has no visible bounds");
    expect(dialogBounds.x).toBeGreaterThanOrEqual(0);
    expect(dialogBounds.x + dialogBounds.width).toBeLessThanOrEqual(375);
    await page.screenshot({ path: "../../../.state/workspace-update-mobile.png", animations: "disabled" });
    await page.setViewportSize(viewport);
    await page.getByTestId("workspace-update-images").setInputFiles({ name: "page.png", mimeType: "image/png", buffer });
    await page.getByTestId("workspace-update-labels").setInputFiles({ name: "labels.json", mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify({
        images: [{ id: 1, file_name: "page.png", width: 80, height: 60 }],
        categories: [{ id: 1, name: "object" }],
        annotations: [{ id: 1, image_id: 1, category_id: 1, bbox: [5, 5, 20, 20], area: 400, iscrowd: 0 }],
      })),
    });
    const updated = page.waitForResponse((response) => response.url().includes("/api/dataset-hub/v1/") && ((response.url().endsWith(`/datasets/${datasetId}/workspace/updates`) && response.request().method() === "POST") || response.status() >= 400));
    await page.getByTestId("workspace-update-submit").click();
    const response = await updated;
    expect(response.status(), await response.text()).toBe(200);
    const submitted = response.request().postDataJSON();
    const replay = await page.request.post(`${hub}/datasets/${datasetId}/workspace/updates`, { headers, data: submitted });
    expect(replay.status(), await replay.text()).toBe(200);
    expect((await replay.json()).generation).toBe(1);
    await expect(page.getByTestId("workspace-update-submit")).toHaveCount(0);
    await page.getByTestId("viewer-mode-table").click();
    await expect(page.getByTestId(`image-open-${digest}`)).toBeVisible();
    await page.getByTestId("workspace-diff-open").click();
    await expect(page.getByTestId("version-diff-summary")).toContainText("0 → 1 ảnh");
    await expect(page.getByTestId(`version-diff-image-${digest}`)).toBeVisible();
    await expect(page.getByTestId("version-label-change-counts")).toContainText("+1 thêm");
    await page.screenshot({ path: "../../../.state/workspace-working-diff.png", animations: "disabled" });
    await page.getByRole("button", { name: "Close", exact: true }).click();
    const freeze = await page.request.post(`${hub}/versions`, { headers, data: {
      dataset_id: datasetId, dataset_name: `workspace-browser-${datasetId}`, dataset_version: "ui-v1",
      created_by: "test", selector: { dataset_id: datasetId },
    }, timeout: 120_000 });
    expect(freeze.status(), await freeze.text()).toBe(201);
    const secondFreeze = await page.request.post(`${hub}/versions`, { headers, data: {
      dataset_id: datasetId, dataset_name: `workspace-browser-${datasetId}`, dataset_version: "ui-v2",
      created_by: "test", selector: { dataset_id: datasetId },
    }, timeout: 120_000 });
    expect(secondFreeze.status(), await secondFreeze.text()).toBe(201);
    await page.reload();
    await page.getByTestId(`image-open-${digest}`).click();
    await expect(page.getByTestId("image-overlay-0")).toBeVisible();
    await page.getByTestId("image-object-0").click();
    const selectedLabel = await page.getByTestId("image-object-details").elementHandle();
    if (!selectedLabel) throw new Error("Selected label details are missing");
    const pollUrl = `/workspace/images/${digest}`;
    const pollResponse = page.waitForResponse((response) => response.url().endsWith(pollUrl));
    await page.waitForRequest((request) => request.url().endsWith(pollUrl));
    expect(await selectedLabel.evaluate((element) => element.isConnected)).toBe(true);
    expect((await pollResponse).ok()).toBe(true);
    expect(await selectedLabel.evaluate((element) => element.isConnected)).toBe(true);
    await page.getByTestId("image-remove").click();
    const removed = page.waitForResponse((response) => response.url().includes("/api/dataset-hub/v1/") && ((response.url().endsWith(`/datasets/${datasetId}/workspace/updates`) && response.request().method() === "POST") || response.status() >= 400));
    await page.getByTestId("workspace-update-submit").click();
    expect((await removed).status()).toBe(200);
    await expect(page.getByTestId(`image-open-${digest}`)).toHaveCount(0);
    await page.getByTestId("workspace-diff-open").click();
    await expect(page.getByTestId("version-diff-summary")).toContainText("1 → 0 ảnh");
    await expect(page.getByTestId("version-label-change-counts")).toContainText("−1 xóa");
    await page.getByTestId("version-diff-before").selectOption("ui-v1");
    await expect(page.getByTestId("version-diff-after")).toBeEnabled();
    await page.getByTestId("version-diff-after").selectOption("ui-v2");
    await expect(page.getByTestId("version-diff-summary")).toContainText("1 → 1 ảnh");
    await expect(page.getByTestId(`version-diff-image-${digest}`)).toHaveCount(0);
    await page.getByTestId("version-diff-swap").click();
    await expect(page.getByTestId("version-diff-before")).toHaveValue("ui-v2");
    await expect(page.getByTestId("version-diff-after")).toHaveValue("ui-v1");
    await expect(page.getByTestId("version-diff-after")).toBeEnabled();
    await page.getByTestId("version-diff-after").selectOption("");
    await expect(page.getByTestId("version-diff-summary")).toContainText("1 → 0 ảnh");
    await expect(page.getByTestId("version-label-change-counts")).toContainText("−1 xóa");
    await page.screenshot({ path: "../../../.state/workspace-removed-diff.png", animations: "disabled" });
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await page.getByTestId("viewer-version").selectOption("ui-v1");
    await page.getByTestId(`image-open-${digest}`).click();
    await expect(page.getByTestId("image-overlay-0")).toBeVisible();
    await expect(page.getByTestId("image-remove")).toHaveCount(0);
  } finally {
    expect((await page.request.delete(`${hub}/datasets/${datasetId}`, { headers })).status()).toBe(204);
  }
});
