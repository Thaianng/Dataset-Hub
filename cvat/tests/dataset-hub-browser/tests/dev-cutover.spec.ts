import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

test("dev data remains accessible after CVAT cutover", async ({ page, baseURL }) => {
  test.skip(!process.env.CVAT_DEV_DATASET_ID, "Requires the existing dev dataset ID");
  if (!baseURL) throw new Error("CVAT browser base URL is required");
  const credentials: { username: string; password: string } = JSON.parse(
    readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"),
  );
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (response) => {
    if (response.status() >= 500 && new URL(response.url()).pathname.startsWith("/api/dataset-hub/")) {
      errors.push(`${response.status()} ${response.url()}`);
    }
  });
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page).toHaveURL(`${baseURL}/datasets`);
  await page.getByTestId(`dataset-open-${process.env.CVAT_DEV_DATASET_ID}`).click();
  for (const tab of ["sources", "versions", "activity", "members", "info", "viewer", "labeling"]) {
    await page.getByTestId(`dataset-tab-${tab}`).click();
    await expect(page).toHaveURL(new RegExp(`tab=${tab}`));
  }
  await expect(page.getByTestId("cvat-provision-open")).toBeVisible();
  await expect(page.locator(".dataset-detail-side-nav").getByTestId("dataset-tab-annotations")).toHaveCount(0);
  await page.getByTestId("dataset-tab-annotations").click();
  await expect(page).toHaveURL(/tab=annotations/);
  await page.reload();
  await expect(page.getByTestId("dataset-tab-annotations")).toBeVisible();
  await page.getByTestId("labeling-work-tab").click();
  await expect(page.getByTestId("cvat-provision-open")).toBeVisible();
  await expect(page.getByTestId("cvat-capacity")).not.toBeVisible();
  await page.getByTestId("cvat-labeling-help").focus();
  await expect(page.locator(".ant-tooltip-inner")).toBeVisible();
  await page.getByTestId("cvat-provision-open").click();
  await expect(page.getByTestId("cvat-capacity")).toBeVisible();
  await page.getByTestId("cvat-capacity").focus();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("cvat-capacity")).not.toBeVisible();
  await page.screenshot({ path: "../../../.state/cvat-dev-dataset.png", fullPage: true });
  await page.setViewportSize({ width: 900, height: 800 });
  await expect(page.getByTestId("cvat-provision-open")).toBeVisible();
  await page.screenshot({ path: "../../../.state/cvat-labeling-narrow.png", fullPage: true });
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.evaluate(() => document.documentElement.setAttribute("data-workspace-session", "active"));
  await page.getByTestId("workspace-switch").click();
  await expect(page).toHaveURL(`${baseURL}/projects`);
  await expect(page.getByTestId("hub-home")).toHaveAttribute("href", "/projects");
  await page.getByTestId("workspace-switch").click();
  await expect(page).toHaveURL(`${baseURL}/datasets`);
  await expect(page.getByTestId("hub-home")).toHaveAttribute("href", "/datasets");
  await expect(page.locator("html")).toHaveAttribute("data-workspace-session", "active");
  await page.getByTestId("hub-create-dataset").click();
  await expect(page).toHaveURL(`${baseURL}/datasets/new`);
  expect(errors).toEqual([]);
});

test("concurrent CVAT provisioning is shown as progress", async ({ page, baseURL }) => {
  test.skip(!process.env.CVAT_DEV_DATASET_ID, "Requires the existing dev dataset ID");
  if (!baseURL) throw new Error("CVAT browser base URL is required");
  const credentials: { username: string; password: string } = JSON.parse(
    readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"),
  );
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await page.getByTestId(`dataset-open-${process.env.CVAT_DEV_DATASET_ID}`).click();
  await page.getByTestId("dataset-tab-labeling").click();
  await page.route("**/api/dataset-hub/v1/datasets/*/cvat/provision", async (route) => {
    await route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ detail: "Dataset has an active annotation or version operation" }) });
  });
  await page.getByTestId("cvat-provision-open").click();
  await expect(page.getByTestId("cvat-capacity")).toBeVisible();
  await page.getByTestId("cvat-provision").click();
  await expect(page.getByTestId("cvat-operation-notice")).toContainText("Một yêu cầu giao ảnh đang chạy", { timeout: 15_000 });
  await expect(page.getByText('{"detail":"Dataset has an active annotation or version operation"}')).toHaveCount(0);
});
