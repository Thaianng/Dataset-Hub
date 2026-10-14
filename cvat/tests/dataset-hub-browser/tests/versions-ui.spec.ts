import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";
import type { VersionResponse } from "../../../cvat-ui/src/components/dataset-hub/api/types";

test("version rows stay readable and preserve compare, review and viewer controls", async ({ page }) => {
  test.skip(!process.env.CVAT_VERSION_UI_FIXTURE || !process.env.CVAT_VERSION_UI_DATASET, "Requires an existing versioned dataset and private connector credentials");
  test.setTimeout(180_000);
  page.setDefaultTimeout(20_000);
  const fixture: { base_url: string; token: string } = JSON.parse(readFileSync(process.env.CVAT_VERSION_UI_FIXTURE!, "utf8"));
  if (typeof fixture.base_url !== "string" || typeof fixture.token !== "string") throw new Error("Version UI fixture requires base_url and token");
  await page.context().setExtraHTTPHeaders({ Authorization: `${fixture.token.includes(".") ? "Bearer" : "Token"} ${fixture.token}` });
  const datasetId = process.env.CVAT_VERSION_UI_DATASET!;
  const url = `${fixture.base_url}/datasets/${datasetId}?tab=versions`;
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(url);
  const response = await page.request.get(`${fixture.base_url}/api/dataset-hub/v1/datasets/${datasetId}/versions`);
  expect(response.status(), await response.text()).toBe(200);
  const versions: VersionResponse[] = await response.json();
  if (!Array.isArray(versions) || versions.length < 2 || versions.some((item) => typeof item.dataset_version !== "string" || !["approved", "pending", "rejected"].includes(item.release_status))) {
    throw new Error("Version UI check requires at least two valid versions");
  }
  const approved = versions.find((item) => item.release_status === "approved");
  const pending = versions.filter((item) => item.release_status === "pending");
  if (!approved || pending.length < 2) throw new Error("Version UI check requires an approved version and two pending versions");
  const panel = page.getByTestId("dataset-versions");
  await expect(panel.locator(".version-entry")).toHaveCount(versions.length);
  await expect(page.getByTestId("version-compare-open")).toBeDisabled();

  for (const viewport of [{ width: 1440, height: 1000 }, { width: 1024, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    for (const version of versions) {
      const card = page.getByTestId(`version-card-${version.dataset_version}`);
      const bounds = await card.boundingBox();
      if (!bounds) throw new Error("Version row requires visible bounds");
      expect.soft(bounds.x).toBeGreaterThanOrEqual(0);
      expect.soft(bounds.x + bounds.width).toBeLessThanOrEqual(viewport.width);
      const heading = card.getByRole("heading", { level: 3 });
      expect.soft(await heading.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
      for (const button of await card.locator("footer .btn").all()) {
        const action = await button.boundingBox();
        if (!action) throw new Error("Version action requires visible bounds");
        expect.soft(action.x).toBeGreaterThanOrEqual(bounds.x);
        expect.soft(action.x + action.width).toBeLessThanOrEqual(bounds.x + bounds.width);
      }
      const training = page.getByTestId(`version-train-${version.dataset_version}`);
      if (version.release_status === "approved") await expect(training).toBeEnabled();
      else await expect(training).toBeDisabled();
    }
    await page.getByTestId(`version-card-${versions[0].dataset_version}`).scrollIntoViewIfNeeded();
    await page.screenshot({ path: `/work/version-after-${viewport.width}.png`, animations: "disabled" });
  }

  await page.setViewportSize({ width: 1440, height: 1000 });
  const first = page.getByTestId(`version-select-${versions[0].dataset_version}`);
  await first.focus();
  await first.press("Space");
  await expect(first).toBeChecked();
  await expect(page.getByTestId(`version-card-${versions[0].dataset_version}`)).toHaveClass(/is-selected/);
  await expect(page.getByTestId("version-compare-open")).toBeDisabled();
  const second = page.getByTestId(`version-select-${versions[1].dataset_version}`);
  await second.press("Space");
  await expect(second).toBeChecked();
  await page.getByTestId("version-compare-open").click();
  await expect(page.getByTestId("version-diff-dialog").getByRole("dialog")).toBeVisible();
  await expect(page.getByTestId("version-diff-before")).toHaveValue(versions[0].dataset_version);
  await expect(page.getByTestId("version-diff-after")).toHaveValue(versions[1].dataset_version);
  await page.getByTestId("version-diff-dialog").getByRole("button", { name: "Close", exact: true }).click();

  for (const version of pending.slice(0, 2)) {
    await page.getByTestId(`version-approve-${version.dataset_version}`).click();
    const noteId = `version-review-note-${encodeURIComponent(version.dataset_version)}`;
    const note = page.getByTestId(noteId);
    await expect(note).toBeVisible();
    await expect(note).toHaveAttribute("id", noteId);
    await expect(page.getByTestId("version-review-confirm")).toHaveCount(1);
    await note.fill("Kiểm tra giao diện, không gửi phê duyệt");
    await page.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
    await expect(note).toHaveCount(0);
  }
  await page.getByTestId(`version-train-${approved.dataset_version}`).click();
  await expect(page.getByTestId("version-training-code")).toContainText(approved.dataset_version);
  await page.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId(`version-revert-${approved.dataset_version}`).click();
  await expect(page.getByTestId("version-revert-name")).toBeVisible();
  await expect(page.getByTestId("version-revert-confirm")).toBeDisabled();
  await page.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId(`version-view-${approved.dataset_version}`).click();
  await expect.poll(() => new URL(page.url()).searchParams.get("v")).toBe(approved.dataset_version);
  await expect.poll(() => new URL(page.url()).searchParams.get("tab")).toBe("viewer");
  expect(errors).toEqual([]);
});
