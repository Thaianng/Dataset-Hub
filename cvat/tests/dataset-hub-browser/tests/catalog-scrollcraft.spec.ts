import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

test("catalog document previews keep navigation and layout stable across scroll and reduced motion", async ({ browser }) => {
  const authFile = process.env.CVAT_CATALOG_AUTH;
  test.skip(!authFile, "Requires an authenticated live catalog with image covers");
  const auth: { base_url: string; token: string } = JSON.parse(readFileSync(authFile!, "utf8"));
  const errors: string[] = [];
  for (const reducedMotion of ["no-preference", "reduce"] as const) {
    const context = await browser.newContext({ reducedMotion, extraHTTPHeaders: { Authorization: `Token ${auth.token}` } });
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(`${auth.base_url}/datasets`);
    const covers = page.getByTestId(/^dataset-cover-/).filter({ has: page.locator("img") });
    await expect(covers.first()).toBeVisible();
    const coverId = await covers.first().getAttribute("data-testid");
    if (!coverId) throw new Error("Loaded catalog cover requires a stable dataset ID");
    const datasetId = coverId.slice("dataset-cover-".length);
    const open = page.getByTestId(`dataset-open-${datasetId}`);
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await page.getByTestId("catalog-heading").scrollIntoViewIfNeeded();
      await expect.poll(() => covers.first().locator("img").evaluate((image: HTMLImageElement) =>
        image.complete && image.naturalWidth > 0)).toBe(true);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: `/tmp/scrollcraft-catalog-${reducedMotion}-${width}.png`, animations: "disabled" });
      const cards = page.getByTestId("catalog-card-view").locator("article");
      await cards.nth(Math.floor(await cards.count() / 2)).scrollIntoViewIfNeeded();
      await page.screenshot({ path: `/tmp/scrollcraft-catalog-middle-${reducedMotion}-${width}.png`, animations: "disabled" });
      const last = page.getByTestId("catalog-card-view").locator("article").last();
      await last.scrollIntoViewIfNeeded();
      await expect(last).toBeInViewport();
      await expect(last.locator("h2")).toHaveCSS("opacity", "1");
      await page.screenshot({ path: `/tmp/scrollcraft-catalog-end-${reducedMotion}-${width}.png`, animations: "disabled" });
      await page.getByTestId("catalog-heading").scrollIntoViewIfNeeded();
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await open.scrollIntoViewIfNeeded();
    const heading = await open.locator("h2").boundingBox();
    if (!heading) throw new Error("Catalog heading must have a layout box");
    await covers.first().hover();
    expect(await covers.first().locator("img").evaluate((image) => {
      const bounds = image.getBoundingClientRect();
      return document.elementFromPoint(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2) === image;
    })).toBe(true);
    if (reducedMotion === "reduce") {
      await expect(covers.first().locator("img")).toHaveCSS("transform", "none");
      await expect(covers.first().locator(".dataset-card-document")).toHaveCSS("animation-name", "none");
    } else {
      await expect.poll(() => covers.first().locator("img").evaluate((image) =>
        getComputedStyle(image).transform)).not.toBe("none");
      await page.screenshot({ path: "/tmp/scrollcraft-catalog-hover.png", animations: "disabled" });
    }
    const hovered = await open.locator("h2").boundingBox();
    expect(hovered?.y).toBeCloseTo(heading.y, 0);
    let searches = 0;
    page.on("request", (request) => { if (new URL(request.url()).pathname.endsWith("/datasets/search")) searches += 1; });
    await page.getByTestId("catalog-view-table").click();
    await expect(page.getByTestId(`dataset-open-${datasetId}`)).toBeVisible();
    await page.getByTestId("catalog-view-cards").click();
    expect(searches).toBe(0);
    await page.getByTestId(`dataset-open-${datasetId}`).focus();
    await expect(page.getByTestId(`dataset-open-${datasetId}`)).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/datasets/${datasetId}`));
    await context.close();
  }
  expect(errors).toEqual([]);
});
