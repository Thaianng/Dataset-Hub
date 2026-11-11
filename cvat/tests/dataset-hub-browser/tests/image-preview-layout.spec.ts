import { readFileSync } from "node:fs";
import { test, expect, type Page } from "@playwright/test";

type PreviewFixture = { base_url: string; token: string; dataset_id: string; review_id: string; image_path: string };

async function expectContainedImage(page: Page, imageName: string): Promise<void> {
  const dialog = page.getByRole("dialog");
  const image = dialog.getByRole("img", { name: imageName, exact: true });
  await expect(image).toBeVisible();
  await image.evaluate((element: HTMLImageElement) => element.decode());
  // Measure both elements in one frame while the dialog's opening animation runs.
  const bounds = await image.evaluate((element) => {
    const container = element.closest('[role="dialog"]');
    if (!container) throw new Error("Image preview must be inside a dialog");
    const frame = container.getBoundingClientRect();
    const rect = element.getBoundingClientRect();
    return { width: rect.width, height: rect.height, left: rect.left, right: rect.right,
      frameLeft: frame.left, frameRight: frame.right };
  });
  expect(bounds.width).toBeGreaterThan(0);
  expect(bounds.height).toBeGreaterThan(0);
  expect(bounds.left).toBeGreaterThanOrEqual(bounds.frameLeft);
  expect(bounds.right).toBeLessThanOrEqual(bounds.frameRight + 1);
}

test("guide and archive previews fit their dialogs on desktop and mobile", async ({ page }) => {
  const path = process.env.CVAT_IMAGE_PREVIEW_FIXTURE;
  test.skip(!path, "Requires a read-only archive fixture with a large image on a live Dataset Hub");
  const fixture: PreviewFixture = JSON.parse(readFileSync(path!, "utf8"));
  for (const key of ["base_url", "token", "dataset_id", "review_id", "image_path"] as const) {
    if (typeof fixture[key] !== "string" || !fixture[key]) {
      throw new Error(`CVAT_IMAGE_PREVIEW_FIXTURE requires ${key}`);
    }
  }
  const origin = new URL(fixture.base_url).origin;
  await page.context().route(`${origin}/**`, (route) => route.continue({
    headers: { ...route.request().headers(), Authorization: `Token ${fixture.token}` },
  }));
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  for (const viewport of [{ width: 1500, height: 795 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await page.goto(`${origin}/docs/guide`);
    await page.getByTestId("guide-visual-walkthrough").locator("summary").click();
    await page.getByTestId("guide-review-controls").click();
    await expectContainedImage(page, "Thanh công cụ CVAT có các nút Save, Gửi duyệt, trạng thái Đã đồng bộ và Lịch sử nhãn");

    await page.goto(`${origin}/datasets/${fixture.dataset_id}?tab=sources`);
    await page.getByTestId(`archive-review-open-${fixture.review_id}`).click();
    const segments = fixture.image_path.split("/");
    for (let index = 0; index < segments.length; index++) {
      await page.getByTestId(`archive-entry-${segments.slice(0, index + 1).join("/")}`).click();
    }
    await expectContainedImage(page, fixture.image_path);
    const image = await page.getByRole("dialog").getByRole("img", { name: fixture.image_path, exact: true }).boundingBox();
    if (!image) throw new Error("Archive image preview is missing");
    expect(image.height).toBeLessThanOrEqual(viewport.height * 0.7 + 1);
  }
  expect(errors).toEqual([]);
});
