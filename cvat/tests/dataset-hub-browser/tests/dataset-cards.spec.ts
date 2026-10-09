import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test, expect, type APIResponse } from "@playwright/test";

test("catalog cards show authenticated first images and preserve search and filters across views", async ({ page }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Uses isolated datasets and real image uploads");
  test.setTimeout(180_000);
  page.setDefaultTimeout(30_000);
  const credentials: { username: string; password: string } = JSON.parse(readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("catalog-card-view")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Login requires a CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value, Referer: page.url() };
  const hub = "/api/dataset-hub/v1";
  const created: string[] = [];
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  async function checked(response: APIResponse, status: number): Promise<APIResponse> {
    expect(response.status(), await response.text()).toBe(status);
    return response;
  }
  try {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await expect(page.locator('[data-testid^="dataset-cover-"] img').first()).toBeVisible();
    await expect.poll(() => page.locator('[data-testid^="dataset-cover-"] img').first().evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
    await page.screenshot({ path: "/tmp/dataset-cards-desktop.png" });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: "/tmp/dataset-cards-mobile.png" });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await page.setViewportSize({ width: 1440, height: 1000 });

    const prefix = `Card smoke ${randomUUID().slice(0, 8)}`;
    for (const suffix of ["Ảnh", "Rỗng"]) {
      const id = randomUUID();
      await checked(await page.request.post(`${hub}/datasets`, { headers, data: {
        dataset_id: id, slug: `cards-${id}`, pretty_name: `${prefix} ${suffix}`,
        task_categories: [suffix === "Ảnh" ? "object-detection" : "visual-question-answering"],
      } }), 201);
      created.push(id);
    }
    const images = await page.evaluate(() => ["#b71c3f", "#2d7b62"].map((color) => {
      const canvas = document.createElement("canvas"); canvas.width = 80; canvas.height = 60;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("Image fixture requires a canvas context");
      context.fillStyle = color; context.fillRect(0, 0, 80, 60);
      return canvas.toDataURL("image/png").split(",")[1];
    }));
    await page.goto(`/datasets/${created[0]}?tab=viewer`);
    await page.getByTestId("workspace-update-open").click();
    await page.getByTestId("workspace-update-images").setInputFiles(images.map((image, index) => ({ name: `card-${index}.png`, mimeType: "image/png", buffer: Buffer.from(image, "base64") })));
    const updating = page.waitForResponse((response) => new URL(response.url()).pathname === `${hub}/datasets/${created[0]}/workspace/updates` && response.request().method() === "POST");
    await page.getByTestId("workspace-update-submit").click();
    await checked(await updating, 200);
    await expect(page.getByTestId("workspace-update-dialog")).toHaveCount(0);

    const assets: { items: Array<{ content_sha256: string; original_name: string }> } = await (await checked(await page.request.post(`${hub}/assets/search`, { headers, data: { dataset_id: created[0], limit: 1 } }), 200)).json();
    const catalog: { items: Array<{ dataset_id: string; cover: { content_sha256: string; original_name: string } | null }> } = await (await checked(await page.request.post(`${hub}/datasets/search`, { headers, data: { query: prefix } }), 200)).json();
    expect(catalog.items.find((item) => item.dataset_id === created[0])?.cover).toEqual({ content_sha256: assets.items[0].content_sha256, original_name: assets.items[0].original_name });
    expect(catalog.items.find((item) => item.dataset_id === created[1])?.cover).toBeNull();
    const thumbnail = await checked(await page.request.get(`${hub}/images/${assets.items[0].content_sha256}/thumbnail`), 200);
    expect(thumbnail.headers()["content-type"]).toContain("image/jpeg");

    await page.goto("/datasets");
    await page.getByTestId("catalog-search").fill(prefix);
    await expect(page.locator('[data-testid^="dataset-card-"]')).toHaveCount(2);
    const cover = page.getByTestId(`dataset-cover-${created[0]}`).locator("img");
    await expect(cover).toHaveAttribute("alt", assets.items[0].original_name);
    await expect.poll(() => cover.evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
    await expect(page.getByTestId(`dataset-cover-${created[1]}`).locator("img")).toHaveCount(0);
    await expect(page.getByTestId("catalog-view-cards")).toHaveAttribute("aria-pressed", "true");
    let searchRequests = 0;
    page.on("request", (request) => { if (new URL(request.url()).pathname === `${hub}/datasets/search`) searchRequests += 1; });
    await page.getByTestId("catalog-view-table").click();
    await expect(page.getByTestId("catalog-card-view")).toHaveCount(0);
    await expect(page.getByTestId(`dataset-open-${created[0]}`)).toBeVisible();
    await expect(page.getByTestId("catalog-search")).toHaveValue(prefix);
    await page.getByTestId("catalog-view-cards").click();
    await expect(page.locator('[data-testid^="dataset-card-"]')).toHaveCount(2);
    expect(searchRequests).toBe(0);
    await expect(page.getByTestId("filter-group-tasks")).toHaveAttribute("aria-expanded", "false");
    await page.getByTestId("filter-group-tasks").click();
    await page.getByTestId("filter-tasks-object-detection").click();
    await expect(page.locator('[data-testid^="dataset-card-"]')).toHaveCount(1);
    await expect(page.getByTestId(`dataset-card-${created[0]}`)).toBeVisible();
    await page.getByTestId("catalog-view-table").click();
    await expect(page.getByTestId(`dataset-open-${created[1]}`)).toHaveCount(0);
    await page.getByTestId("dataset-open-" + created[0]).click();
    await expect(page).toHaveURL(new RegExp(`/datasets/${created[0]}`));
    expect(pageErrors).toEqual([]);
  } finally {
    for (const id of created) await checked(await page.request.delete(`${hub}/datasets/${id}`, { headers }), 204);
  }
});
