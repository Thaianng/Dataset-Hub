import { readFileSync } from "node:fs";
import { test, expect, type Locator } from "@playwright/test";

type ImageSize = { width: number; height: number };
type Fixture = { base_url: string; token: string; dataset_id: string; hash: string; filename: string };

async function stableImageSize(canvas: Locator): Promise<ImageSize> {
  const sizes = await canvas.locator("img").evaluate(async (image: HTMLImageElement) => {
    for (let frame = 0; frame < 8; frame++) await new Promise(requestAnimationFrame);
    const samples: ImageSize[] = [];
    for (let frame = 0; frame < 60; frame++) {
      await new Promise(requestAnimationFrame);
      samples.push({ width: image.clientWidth, height: image.clientHeight });
    }
    return [...new Map(samples.map((size) => [JSON.stringify(size), size])).values()];
  });
  expect(sizes, "Image dimensions must settle without a scrollbar/resize feedback loop").toHaveLength(1);
  expect(sizes[0].width).toBeGreaterThan(0);
  expect(sizes[0].height).toBeGreaterThan(0);
  return sizes[0];
}

// Playwright hides scrollbars by default, which conceals the resizing feedback loop.
test.use({ launchOptions: { ignoreDefaultArgs: ["--hide-scrollbars"] } });

test("landscape image remains stable across overflow, zoom and sidebar resizing", async ({ page }) => {
  const path = process.env.CVAT_IMAGE_RESIZE_FIXTURE;
  test.skip(!path, "Requires a read-only landscape image fixture on a live Dataset Hub");
  const fixture: Fixture = JSON.parse(readFileSync(path!, "utf8"));
  for (const key of ["base_url", "token", "dataset_id", "hash", "filename"] as const) {
    if (typeof fixture[key] !== "string" || !fixture[key]) {
      throw new Error(`CVAT_IMAGE_RESIZE_FIXTURE requires ${key}`);
    }
  }
  const origin = new URL(fixture.base_url).origin;
  await page.context().route(`${origin}/**`, (route) => route.continue({
    headers: { ...route.request().headers(), Authorization: `Token ${fixture.token}` },
  }));
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.setViewportSize({ width: 1500, height: 795 });
  await page.goto(`${origin}/datasets/${fixture.dataset_id}?tab=viewer`);
  await page.getByTestId("viewer-search").fill(fixture.filename);
  await page.getByTestId("viewer-search-submit").click();
  await page.getByTestId("viewer-mode-table").click();
  await page.getByTestId(`image-open-${fixture.hash}`).click();
  const canvas = page.getByTestId("image-label-canvas");
  await canvas.locator("img").evaluate((image: HTMLImageElement) => image.decode());
  await expect(page.getByTestId("image-label-error")).toHaveCount(0);
  const fit = await stableImageSize(canvas);
  await canvas.getByTestId("infer-zoom-in").click();
  expect((await stableImageSize(canvas)).width).toBeGreaterThan(fit.width);
  await canvas.getByTestId("infer-zoom-out").click();
  expect((await stableImageSize(canvas)).width).toBe(fit.width);

  const handle = page.getByRole("separator", { name: "Kéo để đổi độ rộng", exact: true });
  const bounds = await handle.boundingBox();
  if (!bounds) throw new Error("Image inspector resize handle is missing");
  await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
  await page.mouse.down();
  await page.mouse.move(bounds.x - 80, bounds.y + bounds.height / 2);
  await page.mouse.up();
  expect((await stableImageSize(canvas)).width).toBeLessThan(fit.width);

  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1280, height: 800 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await stableImageSize(canvas);
  }
  expect(errors).toEqual([]);
});
