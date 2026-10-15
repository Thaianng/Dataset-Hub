import { readFileSync } from "node:fs";
import { randomUUID, createHash } from "node:crypto";
import { test, expect } from "@playwright/test";

test("image inspector renders HTML documents and tables safely in working and frozen labels", async ({ page }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Uses isolated dev S3 dataset");
  test.setTimeout(180_000);
  page.setDefaultTimeout(30_000);
  const credentials: { username: string; password: string } = JSON.parse(readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  const login = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/auth/login" && response.request().method() === "POST");
  await page.locator('button[type="submit"]').click();
  const loginResponse = await login;
  expect(loginResponse.ok()).toBe(true);
  const authentication: { key: string } = await loginResponse.json();
  if (typeof authentication.key !== "string" || !authentication.key) throw new Error("Native login must return an API token");
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Missing authenticated CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value, Authorization: `Token ${authentication.key}`, Referer: page.url() };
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
    await page.getByTestId("infer-block-0").click();
    const table = page.getByTestId("infer-block-0").locator(".infer-block-content");
    await expect(table.locator("th")).toHaveAttribute("colspan", "2");
    await expect(table.locator("td").first()).toHaveAttribute("rowspan", "2");
    await expect(table).toContainText("100 & 200");
    await expect(table.locator("script, img, iframe, [onerror]")).toHaveCount(0);
    expect(await page.evaluate(() => "__labelScriptRan" in window)).toBe(false);
    expect(unsafeRequests).toEqual([]);
    await page.getByTestId("image-side-view").getByText("Raw").click();
    const source = await page.getByTestId("infer-block-0").locator(".infer-block-raw").innerText();
    expect(JSON.parse(source).text).toBe(html);
    await page.screenshot({ path: "../../../.state/image-label-table.png", animations: "disabled" });
    await page.getByTestId("image-side-view").getByText("Hiển thị").click();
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
    await page.getByTestId("image-side-view").getByText("Raw").click();
    await expect(page.getByTestId("infer-block-2").locator(".infer-block-raw")).toBeVisible();
    expect(JSON.parse(await page.getByTestId("infer-block-2").locator(".infer-block-raw").innerText()).text).toBe(documentHtml);
    await page.getByTestId("image-side-view").getByText("Hiển thị").click();
    await page.screenshot({ path: "../../../.state/image-label-html.png", animations: "disabled" });
    await page.setViewportSize({ width: 700, height: 900 });
    await page.screenshot({ path: "../../../.state/image-label-html-mobile.png", animations: "disabled" });
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.getByTestId("image-view-version").selectOption("table-v1");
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
