import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

test("dataset tabs share layout and keep their controls accessible", async ({ page }) => {
  test.skip(!process.env.CVAT_DEV_DATASET_ID, "Requires an existing dev dataset");
  const credentials: { username: string; password: string } = JSON.parse(
    readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"),
  );
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await page.getByTestId(`dataset-open-${process.env.CVAT_DEV_DATASET_ID}`).click();
  for (const tab of ["viewer", "sources", "versions", "activity", "members", "info"]) {
    await page.getByTestId(`dataset-tab-${tab}`).click();
    const content = page.getByTestId(`dataset-content-${tab}`);
    await expect(content.locator(".hub-tab-header")).toBeVisible();
    await expect(content.locator(".hub-tab-header h2")).toHaveCSS("font-size", "18px");
    await expect(content).toHaveCSS("padding", "24px");
    await content.screenshot({ path: `../../../.state/dataset-tab-${tab}.png` });
  }
  await page.getByTestId("dataset-info-edit").click();
  await expect(page.locator(".metadata-edit-close")).toBeVisible();
  await page.getByTestId("dataset-tab-members").click();
  await expect(page.getByTestId("member-invite-name")).not.toBeVisible();
  await page.getByTestId("member-invite-open").click();
  await page.getByTestId("member-invite-name").fill("preview-only");
  await page.locator("#member-invite-role").focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("member-invite-role")).toContainText("Editor");
  await page.locator(".ant-modal-content").screenshot({ path: "../../../.state/dataset-member-dialog.png" });
  await page.getByTestId("member-invite-name").focus();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("member-invite-name")).not.toBeVisible();
  await page.getByTestId("member-audit-toggle").click();
  await expect(page.locator(".sharing-audit-card")).toHaveAttribute("open", "");
  await page.getByTestId("dataset-tab-viewer").click();
  await page.getByTestId("viewer-mode-grid").click();
  await expect(page.getByTestId("viewer-mode-grid")).toHaveAttribute("aria-pressed", "true");
  await page.getByTestId("viewer-mode-table").click();
  await expect(page.getByTestId("viewer-mode-table")).toHaveAttribute("aria-pressed", "true");
  await page.getByTestId("viewer-filter-toggle").click();
  await expect(page.locator("#viewer-advanced")).toBeVisible();
  await page.getByTestId("viewer-search").fill("preview-query");
  await page.getByTestId("viewer-filter-toggle").click();
  await expect(page.locator("#viewer-advanced")).not.toBeVisible();
  await page.setViewportSize({ width: 1100, height: 800 });
  for (const tab of ["viewer", "sources", "versions", "activity", "members", "info"]) {
    await page.getByTestId(`dataset-tab-${tab}`).click();
    const content = page.getByTestId(`dataset-content-${tab}`);
    await expect(content.locator(".hub-tab-header")).toBeVisible();
    expect(await content.evaluate((element) => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
    await content.screenshot({ path: `../../../.state/dataset-tab-${tab}-narrow.png` });
  }
  expect(errors).toEqual([]);
});
