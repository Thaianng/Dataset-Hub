import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

type FailuresFixture = {
  base_url: string; page_path: string; api_key: string; run_id: string;
  historical_run_id: string; empty_run_id: string; first_hash: string; tail_hash: string; legacy_hash: string;
};

test("Prelabel failures show diagnostics, paginate and switch runs on desktop and mobile", async ({ page }, testInfo) => {
  const path = process.env.CVAT_PRELABEL_FAILURES_FIXTURE;
  test.skip(!path, "Requires a Hub API and isolated failed-run fixtures");
  const fixture: FailuresFixture = JSON.parse(readFileSync(path!, "utf8"));
  for (const key of ["base_url", "page_path", "api_key", "run_id", "historical_run_id", "empty_run_id",
    "first_hash", "tail_hash", "legacy_hash"] as const) {
    if (typeof fixture[key] !== "string" || !fixture[key]) throw new Error(`CVAT_PRELABEL_FAILURES_FIXTURE requires ${key}`);
  }
  const origin = new URL(fixture.base_url).origin;
  await page.context().route(`${origin}/**`, (route) => route.continue({
    headers: { ...route.request().headers(), "X-API-Key": fixture.api_key },
  }));
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin });
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.setViewportSize({ width: 1500, height: 900 });
  await page.goto(new URL(fixture.page_path, origin).href);
  await page.getByTestId("prelabel-failures-open").click();
  const dialog = page.getByTestId("prelabel-failures-dialog");
  const rows = dialog.getByTestId(/^prelabel-failure-/);
  await expect(rows).toHaveCount(50);
  const first = dialog.getByTestId(`prelabel-failure-${fixture.first_hash}`);
  await expect(first).toContainText("ảnh trùng tên.png");
  await expect(first.locator("td").nth(1)).toContainText('HTTP 401: image=0\nEndpoint rejected request; response={"error":"unauthorized"}');
  await expect(first.locator("td").nth(2)).toHaveText("3");
  await expect(rows.locator("img,script")).toHaveCount(0);
  await first.locator("td").nth(1).getByRole("button", { name: "copy" }).click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toContain("HTTP 401: image=0");
  await page.screenshot({ path: testInfo.outputPath("prelabel-failures-desktop.png") });

  await dialog.getByTestId("prelabel-failures-page-2").click();
  await expect(rows).toHaveCount(2);
  await expect(dialog.getByTestId(`prelabel-failure-${fixture.tail_hash}`)).toBeVisible();
  await dialog.getByTestId("prelabel-failures-run").click();
  await page.getByTestId(`prelabel-failures-run-${fixture.historical_run_id}`).click();
  await expect(rows).toHaveCount(1);
  await expect(dialog.getByTestId(`prelabel-failure-${fixture.legacy_hash}`)).toContainText("Không có thông báo lỗi được lưu cho ảnh này.");
  await dialog.getByTestId("prelabel-failures-run").click();
  await page.getByTestId(`prelabel-failures-run-${fixture.empty_run_id}`).click();
  await expect(rows).toHaveCount(0);
  await expect(dialog.getByTestId("prelabel-failures-empty")).toBeVisible();
  await dialog.getByTestId("prelabel-failures-run").click();
  await page.getByTestId(`prelabel-failures-run-${fixture.run_id}`).click();
  await expect(rows).toHaveCount(50);
  await expect(page.getByRole("listbox")).toBeHidden();

  await page.setViewportSize({ width: 390, height: 844 });
  const bounds = await dialog.boundingBox();
  if (!bounds) throw new Error("Prelabel failures dialog is missing");
  expect(bounds.x).toBeGreaterThanOrEqual(0);
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(391);
  const table = dialog.locator(".ant-table-body");
  expect(await table.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("prelabel-failures-mobile.png") });
  expect(errors).toEqual([]);
});
