import { readFileSync } from "node:fs";
import { randomUUID, createHash } from "node:crypto";
import { test, expect } from "@playwright/test";

test("image inspector renders HTML documents and tables safely in working and frozen labels", async ({ page }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Uses isolated dev S3 dataset");
  test.setTimeout(180_000);
  page.setDefaultTimeout(30_000);
  const authPath = process.env.CVAT_BROWSER_AUTH;
  if (!authPath) throw new Error("CVAT_BROWSER_AUTH must point to a private administrator token fixture");
  const auth: { base_url: string; token: string } = JSON.parse(readFileSync(authPath, "utf8"));
  if (!auth.base_url || !auth.token) throw new Error("Browser auth requires a Hub URL and administrator token");
  const headers = { Authorization: `Token ${auth.token}` };
  await page.context().route(`${new URL(auth.base_url).origin}/**`, route =>
    route.continue({ headers: { ...route.request().headers(), ...headers } }));
  const hub = "/api/dataset-hub/v1";
  const datasetId = randomUUID();
  const created = await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: datasetId, slug: `workspace-browser-${datasetId}`, pretty_name: "Workspace browser",
  } });
  expect(created.status(), await created.text()).toBe(201);
  const buffer = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAFAAAAA8CAIAAAB+RarbAAAAY0lEQVR4nO3PQRHAIADAMOCNR5yhdS62uy5R0M597viT9XXA2wzXGa4zXGe4znCd4TrDdYbrDNcZrjNcZ7jOcJ3hOsN1husM1xmuM1xnuM5wneE6w3WG6wzXGa4zXGe4znDdA+9tAYGV1vKTAAAAAElFTkSuQmCC", "base64");
  const digest = createHash("sha256").update(buffer).digest("hex");
  const html = '<table><thead><tr><th colspan="2">Bảng kê</th></tr></thead><tbody><tr><td rowspan="2">Nhóm A</td><td>100 &amp; 200</td></tr><tr><td><strong>Tổng</strong><br>300</td></tr></tbody></table><script>window.__labelScriptRan = true</script><img src="/label-unsafe-image" onerror="window.__labelScriptRan = true">';
  const documentHtml = '<h2 onclick="window.__labelScriptRan = true">Hóa đơn</h2><p>Người mua: <strong>Nguyễn An</strong> &amp; cộng sự</p><ol start="3"><li>Mặt hàng A</li><li>Mặt hàng B</li></ol><blockquote>Đã thanh toán</blockquote><script>window.__labelScriptRan = true</script><iframe src="/label-unsafe-image"></iframe><a href="javascript:window.__labelScriptRan=true">Ghi chú</a>';
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const unsafeRequests: string[] = [];
  page.on("request", (request) => { if (request.url().includes("label-unsafe-image")) unsafeRequests.push(request.url()); });
  try {
    await page.goto(`/datasets/${datasetId}?tab=viewer`);
    await page.getByTestId("workspace-update-open").click();
    await expect(page.getByTestId("workspace-update-images")).toBeVisible();
    await page.screenshot({ path: "../../../.state/workspace-update-dialog.png", animations: "disabled" });
    await page.getByTestId("workspace-update-images").setInputFiles({ name: "page.png", mimeType: "image/png", buffer });
    await page.getByTestId("workspace-update-labels").setInputFiles({ name: "labels.json", mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify({
        images: [{ id: 1, file_name: "page.png", width: 80, height: 60 }],
        categories: [{ id: 1, name: "object" }],
        annotations: [{ id: 1, image_id: 1, category_id: 1, bbox: [5, 5, 20, 20], area: 400, iscrowd: 0, text: html },
          { id: 2, image_id: 1, category_id: 1, bbox: [30, 5, 20, 20], area: 400, iscrowd: 0, text: "Văn bản thường <không phải bảng>" },
          { id: 3, image_id: 1, category_id: 1, bbox: [5, 30, 20, 20], area: 400, iscrowd: 0, text: documentHtml }],
      })),
    });
    const updated = page.waitForResponse((response) => response.url().includes("/api/dataset-hub/v1/") && ((response.url().endsWith(`/datasets/${datasetId}/workspace/updates`) && response.request().method() === "POST") || response.status() >= 400));
    await page.getByTestId("workspace-update-submit").click();
    const response = await updated;
    expect(response.status(), await response.text()).toBe(200);
    const submitted = response.request().postDataJSON();
    await expect(page.getByTestId("workspace-update-submit")).toHaveCount(0);
    const freeze = await page.request.post(`${hub}/versions`, { headers, data: {
      dataset_id: datasetId, dataset_name: `workspace-browser-${datasetId}`, dataset_version: "table-v1",
      created_by: "test", selector: { dataset_id: datasetId },
    }, timeout: 120_000 });
    expect(freeze.status()).toBe(201);
    await page.reload();
    await page.getByTestId("viewer-mode-table").click();
    await page.getByTestId(`image-open-${digest}`).click();
    await expect(page.getByTestId("image-remove")).toBeVisible();
    await expect(page.getByTestId("image-assign")).toBeVisible();
    await expect(page.getByTestId("infer-block-0")).toContainText("100 & 200");
    await page.getByTestId("infer-box-0").focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("infer-block-0").locator(":scope > button")).toHaveAttribute("aria-pressed", "true");
    const originalFill = await page.getByTestId("infer-box-0").evaluate(element => getComputedStyle(element).backgroundColor);
    await page.getByTestId("infer-label-opacity").focus();
    await page.keyboard.press("Home");
    await expect.poll(() => page.getByTestId("infer-box-0").evaluate(element => getComputedStyle(element).backgroundColor)).not.toBe(originalFill);
    const table = page.getByTestId("infer-block-0").locator(".infer-block-content");
    await expect(table.locator("th")).toHaveAttribute("colspan", "2");
    await expect(table.locator("td").first()).toHaveAttribute("rowspan", "2");
    await expect(table).toContainText("100 & 200");
    await expect(table.locator("script, img, iframe, [onerror]")).toHaveCount(0);
    expect(await page.evaluate(() => "__labelScriptRan" in window)).toBe(false);
    expect(unsafeRequests).toEqual([]);
    await page.getByTestId("image-side-raw").click();
    const source = await page.getByTestId("infer-block-0").locator(".infer-block-raw").innerText();
    expect(JSON.parse(source).text).toBe(html);
    await page.screenshot({ path: "../../../.state/image-label-table.png", animations: "disabled" });
    await page.getByTestId("image-side-rendered").click();
    await page.getByTestId("infer-block-1").click();
    await expect(page.getByTestId("infer-block-1").locator(".infer-block-content")).toHaveText("Văn bản thường <không phải bảng>");
    await page.getByTestId("infer-block-2").click();
    const document = page.getByTestId("infer-block-2").locator(".infer-block-content");
    await expect(document.locator("h2")).toHaveText("Hóa đơn");
    await expect(document.locator("strong")).toHaveText("Nguyễn An");
    await expect(document.locator("p")).toHaveText("Người mua: Nguyễn An & cộng sự");
    await expect(document.locator("li")).toHaveCount(2);
    await expect(document.locator("ol")).toHaveAttribute("start", "3");
    await expect(document.locator("blockquote")).toHaveText("Đã thanh toán");
    await expect(document.locator("script, img, iframe, a, [onclick], [style]")).toHaveCount(0);
    await page.getByTestId("image-side-raw").click();
    await expect(page.getByTestId("infer-block-2").locator(".infer-block-raw")).toBeVisible();
    expect(JSON.parse(await page.getByTestId("infer-block-2").locator(".infer-block-raw").innerText()).text).toBe(documentHtml);
    await page.getByTestId("image-side-rendered").click();
    await page.screenshot({ path: "../../../.state/image-label-html.png", animations: "disabled" });
    const refreshed = page.waitForResponse(response => response.url().endsWith(`/workspace/images/${digest}`) && response.request().method() === "POST");
    await page.getByTestId("image-refresh").click();
    expect((await refreshed).ok()).toBe(true);
    await expect(page.getByTestId("infer-block-2").locator(":scope > button")).toHaveAttribute("aria-pressed", "true");
    await page.getByTestId("image-tab-history").click();
    await expect(page.getByTestId("infer-blocks")).toHaveCount(0);
    await page.getByTestId("image-tab-labels").click();
    await expect(page.getByTestId("infer-block-0")).toBeVisible();
    await page.setViewportSize({ width: 700, height: 900 });
    const canvas = await page.getByTestId("image-label-canvas").boundingBox();
    const blocks = await page.getByTestId("infer-blocks").boundingBox();
    if (!canvas || !blocks) throw new Error("The image and its label list must remain available on a compact screen");
    expect(blocks.y).toBeGreaterThanOrEqual(canvas.y + canvas.height);
    expect(blocks.width).toBeGreaterThan(500);
    await page.screenshot({ path: "../../../.state/image-label-html-mobile.png", animations: "disabled" });
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.getByTestId("image-view-version").selectOption("table-v1");
    await expect(page.getByTestId("image-remove")).toHaveCount(0);
    await page.getByTestId("infer-block-0").click();
    await expect(table.locator("th")).toHaveAttribute("colspan", "2");
    await page.getByTestId("infer-block-2").click();
    await expect(document.locator("h2")).toHaveText("Hóa đơn");
    expect(await page.evaluate(() => "__labelScriptRan" in window)).toBe(false);
    expect(unsafeRequests).toEqual([]);
    expect(errors).toEqual([]);
  } finally {
    expect((await page.request.delete(`${hub}/datasets/${datasetId}`, { headers })).status()).toBe(204);
  }
});
