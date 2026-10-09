import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createHash, randomUUID } from "node:crypto";
import { test, expect, type APIResponse } from "@playwright/test";

interface ArchiveFile { path: string; content_sha256: string; annotation_set_id: string | null; references: Array<{ content_sha256: string }> }
interface ArchiveContents {
  manifest: { dataset_id: string; dataset_version: string | null; files: ArchiveFile[] };
  hashes: Record<string, string>;
  labels: string[];
}
interface NativeShape { attributes: Array<{ spec_id: number; value: string }>; [key: string]: object | string | number | boolean }
interface NativeAnnotations { version: number; shapes: NativeShape[]; tags: object[]; tracks: object[] }

function inspectArchive(path: string): ArchiveContents {
  return JSON.parse(execFileSync("python3", ["-c", `
import hashlib,json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as archive:
    assert archive.testzip() is None
    names=archive.namelist()
    assert len(names)==len(set(names))
    assert all(not name.startswith('/') and '..' not in name.split('/') for name in names)
    manifest=json.loads(archive.read('manifest.json'))
    assert all('s3_key' not in item and 's3_bucket' not in item for item in manifest['files'])
    assert set(names)=={'manifest.json',*(item['path'] for item in manifest['files'])}
    print(json.dumps({'manifest':manifest,'hashes':{name:hashlib.sha256(archive.read(name)).hexdigest() for name in names},
        'labels':[archive.read(item['path']).decode() for item in manifest['files'] if item['annotation_set_id']]}))
`, path], { encoding: "utf8" }));
}

test("ZIP downloads include saved CVAT labels and keep frozen versions independent from Live", async ({ page, browser, baseURL }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Uses isolated datasets, real S3 and CVAT");
  test.setTimeout(300_000);
  page.setDefaultTimeout(30_000);
  await page.setViewportSize({ width: 1440, height: 1000 });
  const credentials: { username: string; password: string } = JSON.parse(readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Login requires a CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value, Referer: page.url() };
  const hub = "/api/dataset-hub/v1";
  const datasetId = randomUUID();
  const root = `${hub}/datasets/${datasetId}`;
  const anonymous = await browser.newContext({ baseURL });
  let created = false;
  let taskId: number | null = null;
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  async function checked(response: APIResponse, status: number): Promise<APIResponse> {
    expect(response.status(), await response.text()).toBe(status);
    return response;
  }
  async function waitForSync(id: number): Promise<void> {
    await expect.poll(async () => {
      const response = await checked(await page.request.get(`${hub}/cvat/tasks/${id}/sync`), 200);
      const state: { state: string; error: string | null } = await response.json();
      if (state.error) throw new Error(state.error);
      return state.state;
    }, { timeout: 60_000 }).toBe("synced");
  }
  async function waitForExport(id: string): Promise<void> {
    await expect.poll(async () => {
      const response = await checked(await page.request.get(`${root}/exports/${id}`), 200);
      const state: { state: string; error: string | null } = await response.json();
      if (state.error) throw new Error(state.error);
      return state.state;
    }, { timeout: 60_000 }).toBe("ready");
  }
  try {
    await checked(await page.request.post(`${hub}/datasets`, { headers, data: {
      dataset_id: datasetId, slug: `download-${datasetId}`, pretty_name: "Tài liệu thử tải ZIP", task_categories: ["object-detection"],
    } }), 201);
    created = true;
    const emptyJob: { export_id: string } = await (await checked(await page.request.post(`${root}/exports`, { headers, data: { dataset_version: null } }), 202)).json();
    await waitForExport(emptyJob.export_id);
    const empty = await checked(await page.request.get(`${root}/exports/${emptyJob.export_id}/download`), 200);
    expect(empty.headers()["content-type"]).toContain("application/zip");
    expect(Number(empty.headers()["content-length"])).toBe((await empty.body()).length);

    const images = await page.evaluate(() => ["#b92747", "#207662"].map((color) => {
      const canvas = document.createElement("canvas"); canvas.width = 80; canvas.height = 60;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("Fixture requires a canvas context");
      context.fillStyle = color; context.fillRect(0, 0, 80, 60);
      return canvas.toDataURL("image/png").split(",")[1];
    }));
    const buffers = images.map((image) => Buffer.from(image, "base64"));
    const hashes = buffers.map((buffer) => createHash("sha256").update(buffer).digest("hex"));
    const originalText = "Nhãn trước khi đóng version";
    const updatedText = "Nhãn vừa lưu trên CVAT";
    await page.goto(`/datasets/${datasetId}?tab=viewer`);
    await page.getByTestId("workspace-update-open").click();
    await page.getByTestId("workspace-update-images").setInputFiles(buffers.map((buffer, index) => ({ name: `page-${index}.png`, mimeType: "image/png", buffer })));
    await page.getByTestId("workspace-update-labels").setInputFiles({ name: "labels.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({
      images: buffers.map((_, index) => ({ id: index + 1, file_name: `page-${index}.png`, width: 80, height: 60 })),
      categories: [{ id: 1, name: "object" }],
      annotations: buffers.map((_, index) => ({ id: index + 1, image_id: index + 1, category_id: 1,
        bbox: [5, 5, 20, 20], area: 400, iscrowd: 0, text: originalText })),
    })) });
    const updating = page.waitForResponse((response) => new URL(response.url()).pathname === `${root}/workspace/updates` && response.request().method() === "POST");
    await page.getByTestId("workspace-update-submit").click();
    await checked(await updating, 200);
    await expect(page.getByTestId("workspace-update-dialog")).toHaveCount(0);
    const tasks: Array<{ task_id: number }> = await (await checked(await page.request.post(`${root}/cvat/provision`, { headers,
      data: { task: "object-detection", labels: ["object"], capacity: 10 }, timeout: 120_000 }), 201)).json();
    taskId = tasks[0].task_id;
    await waitForSync(taskId);
    await checked(await page.request.post(`${hub}/versions`, { headers, data: {
      dataset_id: datasetId, dataset_name: `download-${datasetId}`, dataset_version: "before-edit",
      created_by: "test", selector: { dataset_id: datasetId }, split: { train: 100, val: 0, test: 0 },
    }, timeout: 120_000 }), 201);

    const jobs: { results: Array<{ id: number }> } = await (await checked(await page.request.get(`/api/jobs?task_id=${taskId}`), 200)).json();
    const path = `/api/jobs/${jobs.results[0].id}/annotations`;
    const initial = await checked(await page.request.get(path), 200);
    const labels: NativeAnnotations = await initial.json();
    expect(labels.shapes).toHaveLength(2);
    const generation = initial.headers()["x-hub-generation"];
    if (!generation) throw new Error("Native annotation response requires a generation header");
    await checked(await page.request.patch(`${path}?action=update`, { headers: { ...headers, "X-Hub-Generation": generation }, data: {
      ...labels, shapes: labels.shapes.map((shape) => ({ ...shape, attributes: shape.attributes.map((attribute) => ({
        ...attribute, value: attribute.value === originalText ? updatedText : attribute.value,
      })) })),
    } }), 200);
    await waitForSync(taskId);
    const working: { generation: number } = await (await checked(await page.request.get(`${root}/working-state`), 200)).json();
    await checked(await page.request.post(`${root}/workspace/updates`, { headers, data: {
      update_id: randomUUID(), expected_generation: working.generation, remove_hashes: [hashes[1]], annotation_set_ids: [],
    }, timeout: 120_000 }), 200);
    await waitForSync(taskId);

    await page.goto(`/datasets/${datasetId}?tab=info`);
    await page.getByTestId("dataset-download-open").click();
    await expect(page.getByTestId("dataset-download-dialog")).toBeVisible();
    await expect(page.getByTestId("dataset-download-prepare")).toBeEnabled();
    await page.screenshot({ path: "/tmp/dataset-download-desktop.png", animations: "disabled" });
    await page.setViewportSize({ width: 390, height: 844 });
    const bounds = await page.locator(".dataset-download-dialog").boundingBox();
    const action = await page.getByTestId("dataset-download-prepare").boundingBox();
    if (!bounds || !action) throw new Error("Download modal and action must have visible bounds");
    expect(bounds.x).toBeGreaterThanOrEqual(0);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(390);
    expect(action.y + action.height).toBeLessThanOrEqual(844);
    await page.screenshot({ path: "/tmp/dataset-download-mobile.png", animations: "disabled" });
    await page.setViewportSize({ width: 1440, height: 1000 });
    const liveDownloading = page.waitForEvent("download", { timeout: 90_000 });
    await page.getByTestId("dataset-download-prepare").click();
    const liveDownload = await liveDownloading;
    expect(liveDownload.suggestedFilename()).toBe(`download-${datasetId}-live.zip`);
    await liveDownload.saveAs("/tmp/dataset-download-live.zip");
    const live = inspectArchive("/tmp/dataset-download-live.zip");
    expect(live.manifest.dataset_id).toBe(datasetId);
    expect(live.manifest.dataset_version).toBeNull();
    expect(live.manifest.files.filter((file) => file.annotation_set_id === null).map((file) => file.content_sha256)).toEqual([hashes[0]]);
    expect(live.labels.join("\n")).toContain(updatedText);
    expect(live.labels.join("\n")).not.toContain(originalText);
    for (const file of live.manifest.files) expect(live.hashes[file.path]).toBe(file.content_sha256);
    const liveLink = await page.getByTestId("dataset-download-file").getAttribute("href");
    if (!liveLink) throw new Error("Ready ZIP requires a protected download link");
    expect([401, 403]).toContain((await anonymous.request.get(liveLink)).status());

    await page.getByTestId("dataset-download-close").click();
    await page.goto(`/datasets/${datasetId}?tab=info&v=before-edit`);
    await page.getByTestId("dataset-download-open").click();
    const frozenDownloading = page.waitForEvent("download", { timeout: 90_000 });
    await page.getByTestId("dataset-download-prepare").click();
    await (await frozenDownloading).saveAs("/tmp/dataset-download-frozen.zip");
    const frozen = inspectArchive("/tmp/dataset-download-frozen.zip");
    expect(frozen.manifest.dataset_version).toBe("before-edit");
    expect(frozen.manifest.files.filter((file) => file.annotation_set_id === null).map((file) => file.content_sha256).sort()).toEqual([...hashes].sort());
    expect(frozen.labels.join("\n")).toContain(originalText);
    expect(frozen.labels.join("\n")).not.toContain(updatedText);
    for (const file of frozen.manifest.files) expect(frozen.hashes[file.path]).toBe(file.content_sha256);
    await page.getByTestId("dataset-download-close").click();

    const cancelled: { export_id: string } = await (await checked(await page.request.post(`${root}/exports`, { headers, data: { dataset_version: null } }), 202)).json();
    await checked(await page.request.delete(`${root}/exports/${cancelled.export_id}`, { headers }), 204);
    await expect.poll(async () => (await page.request.get(`${root}/exports/${cancelled.export_id}`)).status(), { timeout: 20_000 }).toBe(404);
    await checked(await page.request.post(`${root}/exports`, { headers, data: { dataset_version: "does-not-exist" } }), 404);
    expect(pageErrors).toEqual([]);
  } finally {
    await anonymous.close();
    if (taskId !== null) await waitForSync(taskId);
    if (created) await checked(await page.request.delete(root, { headers }), 204);
  }
});
