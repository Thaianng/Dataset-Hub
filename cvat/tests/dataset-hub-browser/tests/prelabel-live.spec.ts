import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

type LiveFixture = {
  base_url: string; api_key: string; progress_dataset_id: string; progress_run_id: string;
  progress_ready_hash: string; progress_waiting_hash: string; retry_dataset_id: string;
  retry_run_id: string; retry_waiting_hash: string;
};

test.use({ actionTimeout: 10_000 });

test("view completed Prelabel images while running, then configure a failed-only retry", async ({ page }, testInfo) => {
  const path = process.env.CVAT_PRELABEL_LIVE_FIXTURE;
  test.skip(!path, "Requires isolated Hub API, PostgreSQL and S3 fixtures");
  const fixture: LiveFixture = JSON.parse(readFileSync(path!, "utf8"));
  for (const key of ["base_url", "api_key", "progress_dataset_id", "progress_run_id", "progress_ready_hash",
    "progress_waiting_hash", "retry_dataset_id", "retry_run_id", "retry_waiting_hash"] as const) {
    if (typeof fixture[key] !== "string" || !fixture[key]) throw new Error(`CVAT_PRELABEL_LIVE_FIXTURE requires ${key}`);
  }
  const origin = new URL(fixture.base_url).origin;
  await page.context().route(`${origin}/**`, (route) => route.continue({
    headers: { ...route.request().headers(), "X-API-Key": fixture.api_key },
  }));
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.setViewportSize({ width: 1500, height: 900 });
  await page.goto(`${origin}/?dataset=${fixture.progress_dataset_id}`);
  await page.getByTestId("viewer-version").selectOption(`@prelabel/${fixture.progress_run_id}`);
  await expect(page.getByTestId("prelabel-live-count")).toHaveText("1/2 ảnh đã có kết quả");
  await expect(page.getByTestId(`prelabel-result-open-${fixture.progress_waiting_hash}`)).toHaveCount(0);
  await expect(page.getByTestId("images-remove")).toHaveCount(0);
  await page.getByTestId(`prelabel-result-open-${fixture.progress_ready_hash}`).click();
  const preview = page.getByTestId("prelabel-result-preview").getByRole("dialog");
  await expect(preview.getByTestId("infer-box-0")).toBeVisible();
  await expect(preview.getByTestId("infer-block-0")).toContainText("Stored Prelabel content");
  const image = preview.getByTestId("infer-canvas").locator("img");
  await image.evaluate((element: HTMLImageElement) => element.decode());
  const poll = await page.waitForResponse((response) => response.url().includes(`/prelabel/runs/${fixture.progress_run_id}/results?`));
  expect(poll.ok()).toBe(true);
  await expect(preview).toBeVisible();
  await preview.getByTestId("prelabel-result-raw").click();
  await expect(preview.getByTestId("infer-block-0")).toContainText("<p>Stored Prelabel content</p>");
  await page.screenshot({ path: testInfo.outputPath("prelabel-live-desktop.png"), animations: "disabled" });
  await page.setViewportSize({ width: 390, height: 844 });
  const bounds = await preview.boundingBox();
  if (!bounds) throw new Error("Prelabel result preview is missing");
  expect(bounds.x).toBeGreaterThanOrEqual(0);
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(391);
  const block = await preview.getByTestId("infer-block-0").boundingBox();
  if (!block) throw new Error("Stored Prelabel label is missing on mobile");
  expect(block.y + block.height).toBeLessThanOrEqual(bounds.y + bounds.height);
  await page.screenshot({ path: testInfo.outputPath("prelabel-live-mobile.png"), animations: "disabled" });
  await preview.getByRole("button", { name: "Close", exact: true }).click();
  await page.reload();
  await expect(page.getByTestId("viewer-version")).toHaveValue(`@prelabel/${fixture.progress_run_id}`);
  await expect(page.getByTestId("prelabel-live-count")).toHaveText("1/2 ảnh đã có kết quả");

  await page.setViewportSize({ width: 1500, height: 900 });
  await page.goto(`${origin}/?dataset=${fixture.retry_dataset_id}`);
  await page.getByTestId("prelabel-failures-open").click();
  await page.getByTestId("prelabel-retry-open").click();
  await expect(page.locator("#prelabel-max-tokens")).toHaveValue("8192");
  await expect(page.getByTestId("prelabel-sample")).toContainText("retry-1.png");
  await expect(page.locator("#prelabel-task")).toBeDisabled();
  await page.locator("#prelabel-max-tokens").fill("16384");
  await expect(page.getByTestId("prelabel-endpoint-start")).toBeDisabled();
  await page.screenshot({ path: testInfo.outputPath("prelabel-retry-parameters.png"), animations: "disabled" });
  const request = page.waitForRequest((entry) => entry.method() === "POST" && entry.url().endsWith("/prelabel/preview"));
  await page.getByTestId("prelabel-preview").click();
  const submitted = (await request).postDataJSON();
  expect(submitted.content_sha256).toBe(fixture.retry_waiting_hash);
  expect(submitted.max_tokens).toBe(16384);
  await page.getByRole("button", { name: "Close", exact: true }).click();
  expect(errors).toEqual([]);
});
