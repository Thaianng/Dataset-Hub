import { readFileSync } from "node:fs";
import { randomUUID, createHash } from "node:crypto";
import { test, expect } from "@playwright/test";

test("image inspector renders HTML tables safely in working and frozen labels", async ({ page }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Uses isolated dev S3 dataset");
  test.setTimeout(180_000);
  page.setDefaultTimeout(30_000);
  const credentials: { username: string; password: string } = JSON.parse(readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Missing authenticated CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value };
  const hub = "/api/dataset-hub/v1";
  const datasetId = randomUUID();
  expect((await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: datasetId, slug: `workspace-browser-${datasetId}`, pretty_name: "Workspace browser",
  } })).status()).toBe(201);
  const buffer = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAFAAAAA8CAIAAAB+RarbAAAAY0lEQVR4nO3PQRHAIADAMOCNR5yhdS62uy5R0M597viT9XXA2wzXGa4zXGe4znCd4TrDdYbrDNcZrjNcZ7jOcJ3hOsN1husM1xmuM1xnuM5wneE6w3WG6wzXGa4zXGe4znDdA+9tAYGV1vKTAAAAAElFTkSuQmCC", "base64");
  const digest = createHash("sha256").update(buffer).digest("hex");
  const html = '<table><thead><tr><th colspan="2">Bảng kê</th></tr></thead><tbody><tr><td rowspan="2">Nhóm A</td><td>100 &amp; 200</td></tr><tr><td><strong>Tổng</strong><br>300</td></tr></tbody></table><script>window.__labelScriptRan = true</script><img src="/label-unsafe-image" onerror="window.__labelScriptRan = true">';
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
          { id: 2, image_id: 1, category_id: 1, bbox: [30, 5, 20, 20], area: 400, iscrowd: 0, text: "Văn bản thường <không phải bảng>" }],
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
    await page.getByTestId("image-object-0").click();
    const table = page.getByTestId("image-label-table");
    await expect(table.locator("th")).toHaveAttribute("colspan", "2");
    await expect(table.locator("td").first()).toHaveAttribute("rowspan", "2");
    await expect(table).toContainText("100 & 200");
    await expect(table.locator("script, img, iframe, [onerror]")).toHaveCount(0);
    expect(await page.evaluate(() => "__labelScriptRan" in window)).toBe(false);
    expect(unsafeRequests).toEqual([]);
    await page.getByTestId("image-label-source-toggle").click();
    const source = await page.getByTestId("image-label-source").innerText();
    expect(JSON.parse(source).text).toBe(html);
    await page.screenshot({ path: "../../../.state/image-label-table.png", animations: "disabled" });
    await page.getByTestId("image-object-1").click();
    await expect(table).toHaveCount(0);
    await expect(page.getByTestId("image-label-text")).toHaveText("Văn bản thường <không phải bảng>");
    await page.getByTestId("image-view-version").selectOption("table-v1");
    await page.getByTestId("image-object-0").click();
    await expect(table.locator("th")).toHaveAttribute("colspan", "2");
    expect(errors).toEqual([]);
  } finally {
    expect((await page.request.delete(`${hub}/datasets/${datasetId}`, { headers })).status()).toBe(204);
  }
});
