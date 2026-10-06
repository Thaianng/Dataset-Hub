import { readFileSync } from "node:fs";
import { randomUUID, createHash } from "node:crypto";
import { test, expect } from "@playwright/test";

test("CVAT table editor applies cell text through the native save workflow", async ({ page }) => {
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
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  let provisionedTask: number | null = null;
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
    const provision = await page.request.post(`${hub}/datasets/${datasetId}/cvat/provision`, { headers, data: {
      task: "object-detection", labels: ["object"], capacity: 10,
    }, timeout: 120_000 });
    expect(provision.status(), await provision.text()).toBe(201);
    const tasks: { task_id: number }[] = await provision.json();
    provisionedTask = tasks[0].task_id;
    const jobs = await page.request.get(`/api/jobs?task_id=${tasks[0].task_id}`);
    expect(jobs.ok()).toBe(true);
    const job: { id: number } = (await jobs.json()).results[0];
    await page.goto(`/tasks/${tasks[0].task_id}/jobs/${job.id}`);
    await expect(page.locator("#cvat_canvas_content")).toBeVisible({ timeout: 30000 });
    await page.locator('.cvat-objects-sidebar-states-header [aria-label="caret-down"]').click();
    const preview = page.getByTestId("attribute-html-preview").first();
    await expect(preview).toBeVisible();
    await expect(preview.locator("th")).toHaveAttribute("colspan", "2");
    await expect(preview.locator("td").first()).toHaveAttribute("rowspan", "2");
    await expect(preview).toContainText("100 & 200");
    await expect(preview.locator("script, img, iframe, [onerror]")).toHaveCount(0);
    await page.screenshot({ path: "../../../.state/cvat-attribute-html-preview.png", animations: "disabled" });
    await page.getByTestId("cvat-table-edit-open").first().click();
    const cell = page.getByTestId("cvat-table-editor-cell-1");
    const reference = page.getByTestId("table-reference-image");
    await expect(reference).toBeVisible();
    await expect.poll(() => reference.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
    const cropWidth = await reference.evaluate((image: HTMLImageElement) => image.naturalWidth);
    await page.getByTestId("table-reference-whole").click();
    await expect.poll(() => reference.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(cropWidth);
    await page.getByTestId("table-reference-whole").click();
    const editorTable = page.getByTestId("cvat-table-editor-table-0");
    await page.getByTestId("cvat-table-editor-cell-0").click();
    await page.getByTestId("table-split").click();
    await expect(editorTable.locator("th")).toHaveCount(2);
    await page.getByTestId("cvat-table-editor-cell-0").click();
    await page.getByTestId("cvat-table-editor-cell-1").click({ modifiers: ["Shift"] });
    await page.getByTestId("table-merge").click();
    await expect(editorTable.locator("th")).toHaveCount(1);
    await expect(editorTable.locator("th")).toHaveAttribute("colspan", "2");
    await page.getByTestId("table-undo").click();
    await expect(editorTable.locator("th")).toHaveCount(2);
    await page.getByTestId("table-undo").click();
    await cell.click();
    await page.getByTestId("table-split").click();
    await expect(editorTable.locator("td")).toHaveCount(4);
    await page.getByTestId("table-undo").click();
    await page.getByTestId("cvat-table-editor-cell-2").click();
    await page.getByTestId("table-insert").click();
    await page.getByTestId("table-row-after").click();
    await expect(editorTable.locator("tr")).toHaveCount(4);
    await page.getByTestId("table-undo").click();
    await page.getByTestId("cvat-table-editor-cell-2").click();
    await page.getByTestId("table-insert").click();
    await page.getByTestId("table-column-after").click();
    await expect(editorTable.locator("td")).toHaveCount(5);
    await page.getByTestId("table-undo").click();
    await cell.click();
    await page.getByTestId("table-delete").click();
    await page.getByTestId("table-delete-row").click();
    await expect(editorTable.locator("tr")).toHaveCount(2);
    await page.getByTestId("table-undo").click();
    await page.getByTestId("cvat-table-editor-cell-2").click();
    await page.getByTestId("table-delete").click();
    await page.getByTestId("table-delete-column").click();
    await expect(editorTable.locator("td")).toHaveCount(1);
    await page.getByTestId("table-undo").click();
    await page.getByTestId("cvat-table-editor-cell-2").click();
    await page.getByTestId("table-delete").click();
    await page.getByTestId("table-clear-cells").click();
    await expect(page.getByTestId("cvat-table-editor-cell-2")).toHaveValue("");
    await page.getByTestId("table-undo").click();

    await expect(page.getByTestId("cvat-table-editor-table-0").locator("th")).toHaveAttribute("colspan", "2");
    await expect(cell).toHaveValue("Nhóm A");
    await cell.fill("discard this edit");
    await page.getByTestId("cvat-table-edit-cancel").click();
    await page.getByTestId("cvat-table-edit-open").first().click();
    await expect(cell).toHaveValue("Nhóm A");
    await cell.fill("x".repeat(65536));
    await page.getByTestId("cvat-table-edit-apply").click();
    await expect(page.locator(".cvat-table-editor .ant-alert-error")).toBeVisible();
    const edited = "Nhóm B & <ghi chú>\nDòng hai";
    await cell.fill(edited);
    await page.getByTestId("cvat-table-editor-cell-2").click();
    await page.getByTestId("table-insert").click();
    await page.getByTestId("table-row-after").click();
    await expect(editorTable.locator("tr")).toHaveCount(4);

    await page.screenshot({ path: "../../../.state/cvat-table-editor.png", animations: "disabled" });
    await page.getByTestId("cvat-table-edit-apply").click();
    await expect(cell).not.toBeVisible();
    await expect.poll(() => preview.locator("td").first().innerText()).toBe(edited);
    await expect(preview.locator("tr")).toHaveCount(4);
    const saving = page.waitForResponse((response) => response.url().includes(`/jobs/${job.id}/annotations`) && response.request().method() === "PATCH");
    await page.locator(".cvat-annotation-header-save-button").click();
    expect((await saving).ok()).toBe(true);
    const saved = await page.request.get(`/api/jobs/${job.id}/annotations`);
    expect(saved.ok()).toBe(true);
    const shapes: { attributes: { value: string }[] }[] = (await saved.json()).shapes;
    const stored = shapes.flatMap((shape) => shape.attributes).find((attribute) => attribute.value.includes("<table"));
    if (!stored) throw new Error("Saved job has no HTML table attribute");
    expect(stored.value).toContain("Nhóm B &amp; &lt;ghi chú&gt;<br>Dòng hai");
    expect(stored.value).toContain('rowspan="3"');
    expect(stored.value).toContain('<strong>Tổng</strong>');
    expect((stored.value.match(/<tr[\s>]/g) || []).length).toBe(4);
    await page.reload();
    await expect(page.locator("#cvat_canvas_content")).toBeVisible({ timeout: 30000 });
    await page.locator('.cvat-objects-sidebar-states-header [aria-label="caret-down"]').click();
    await page.getByTestId("cvat-table-edit-open").first().click();
    await expect(cell).toHaveValue(edited);
    await expect(editorTable.locator("tr")).toHaveCount(4);
    await page.getByTestId("cvat-table-edit-cancel").click();

    const enabled = await page.request.post(`${hub}/cvat/tasks/${tasks[0].task_id}/document-labels`, { headers });
    expect(enabled.status(), await enabled.text()).toBe(200);
    const definitions = await page.request.get(`/api/labels?task_id=${tasks[0].task_id}`);
    expect(definitions.ok()).toBe(true);
    const documentLabels: { results: { id: number; name: string; attributes: { id: number; name: string }[] }[] } = await definitions.json();
    expect(Array.isArray(documentLabels.results)).toBe(true);
    const documentHtml = '<h2>Kết luận</h2><p><strong>Nhận xét</strong>: 100 &amp; 200</p><ul><li>Dòng đầu</li><li>Dòng thứ hai</li></ul><script>window.__labelScriptRan = true</script><img src="/label-unsafe-image" onerror="window.__labelScriptRan = true">';
    const tags = ["kie", "qa"].map((kind) => {
      const definition = documentLabels.results.find((label) => label.name === kind.toUpperCase());
      const content = definition?.attributes.find((attribute) => attribute.name === "content");
      if (!definition || !content || !Number.isInteger(definition.id) || !Number.isInteger(content.id)) {
        throw new Error(`Native document label requires integer label/content IDs: kind=${kind}`);
      }
      return { frame: 0, label_id: definition.id, group: 0, source: "manual", attributes: [{ spec_id: content.id,
        value: JSON.stringify({ kind, key: kind === "qa" ? "Nội dung kết luận là gì?" : "summary", value: documentHtml }) }] };
    });
    const beforeSeed = await page.request.get(`/api/jobs/${job.id}/annotations`);
    expect(beforeSeed.ok()).toBe(true);
    const generation = beforeSeed.headers()["x-hub-generation"];
    if (!generation) throw new Error(`Native annotations require X-Hub-Generation: job=${job.id}`);
    const beforeDocuments: { version: number; shapes: { id: number; attributes: { spec_id: number; value: string }[] }[] } = await beforeSeed.json();
    expect(Number.isInteger(beforeDocuments.version)).toBe(true);
    expect(Array.isArray(beforeDocuments.shapes)).toBe(true);
    const seeded = await page.request.patch(`/api/jobs/${job.id}/annotations?action=create`, {
      headers: { ...headers, "X-Hub-Generation": generation },
      data: { version: beforeDocuments.version, shapes: [], tracks: [], tags },
    });
    expect(seeded.status(), await seeded.text()).toBe(200);
    const afterSeed = await page.request.get(`/api/jobs/${job.id}/annotations`);
    expect(afterSeed.ok()).toBe(true);
    const afterDocuments: typeof beforeDocuments = await afterSeed.json();
    expect(afterDocuments.shapes).toEqual(beforeDocuments.shapes);
    await page.reload();
    await expect(page.locator("#cvat_canvas_content")).toBeVisible({ timeout: 30000 });
    await page.getByTestId("document-label-tab").click();
    for (const kind of ["kie", "qa"]) {
      await page.getByTestId(`document-mode-${kind}`).click();
      const documentPreview = page.getByTestId("document-html-preview");
      await expect(documentPreview).toBeVisible();
      await expect(documentPreview.locator("h2")).toHaveText("Kết luận");
      await expect(documentPreview.locator("li")).toHaveCount(2);
      await expect(documentPreview).toContainText("100 & 200");
      await expect(documentPreview.locator("script, img, iframe, [onerror]")).toHaveCount(0);
      await page.screenshot({ path: `../../../.state/cvat-document-html-${kind}.png`, animations: "disabled" });
      await page.getByTestId("document-edit").click();
      await expect(page.getByTestId("document-value")).toHaveValue(documentHtml);
    }
    expect(await page.evaluate(() => Reflect.get(window, "__labelScriptRan"))).toBeUndefined();
    expect(errors).toEqual([]);
    expect(unsafeRequests).toEqual([]);
  } finally {
    if (provisionedTask !== null) {
      await expect.poll(async () => {
        const sync = await page.request.get(`${hub}/cvat/tasks/${provisionedTask}/sync`);
        expect(sync.ok()).toBe(true);
        const status: { state: string; error: string | null } = await sync.json();
        if (status.error) throw new Error(status.error);
        return status.state;
      }, { timeout: 60000 }).toBe("synced");
    }
    for (let attempt = 0; attempt < 10; attempt++) {
      const removed = await page.request.delete(`${hub}/datasets/${datasetId}`, { headers });
      if (removed.status() === 204) break;
      const body = await removed.text();
      if (removed.status() !== 409 || !body.includes("active annotation or version operation") || attempt === 9) {
        throw new Error(`Dataset cleanup failed: dataset=${datasetId}, status=${removed.status()}, body=${body}`);
      }
      console.warn("Waiting for checkpoint lock before test cleanup", { datasetId, attempt, body });
      await page.waitForTimeout(1000);
    }
  }
});

test("existing test task opens its table without changing annotations", async ({ page }) => {
  const credentials: { username: string; password: string } = JSON.parse(readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"));
  const target: { task: number; job: number; frame: number } = JSON.parse(readFileSync(new URL("../../../../.state/table-editor-task.json", import.meta.url), "utf8"));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  await page.goto(`/tasks/${target.task}/jobs/${target.job}?frame=${target.frame}`);
  await expect(page.locator("#cvat_canvas_content")).toBeVisible({ timeout: 30000 });
  const original = await page.request.get(`/api/jobs/${target.job}/annotations`);
  expect(original.ok()).toBe(true);
  const before = await original.json();
  await page.locator('.cvat-objects-sidebar-states-header [aria-label="caret-down"]').click();
  const preview = page.getByTestId("attribute-html-preview").first();
  await expect(preview).toBeVisible();
  await expect(preview.locator("table")).toBeVisible();
  await expect(preview.locator("script, img, iframe, [onerror]")).toHaveCount(0);
  await page.getByTestId("cvat-table-edit-open").first().click();
  await expect(page.getByTestId("cvat-table-editor-table-0")).toBeVisible();
  await expect(page.getByTestId("table-reference-image")).toBeVisible();
  await expect.poll(() => page.getByTestId("table-reference-image").evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  await page.screenshot({ path: "../../../.state/cvat-existing-table-editor.png", animations: "disabled" });
  await page.setViewportSize({ width: 700, height: 900 });
  const bounds = await page.locator(".cvat-table-editor.ant-modal").boundingBox();
  if (!bounds) throw new Error("Table editor has no visible bounds");
  expect(bounds.x).toBeGreaterThanOrEqual(0);
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(700);
  await page.screenshot({ path: "../../../.state/cvat-table-editor-narrow.png", animations: "disabled" });

  await page.getByTestId("cvat-table-edit-cancel").click();
  const after = await page.request.get(`/api/jobs/${target.job}/annotations`);
  expect(after.ok()).toBe(true);
  expect(await after.json()).toEqual(before);
});
