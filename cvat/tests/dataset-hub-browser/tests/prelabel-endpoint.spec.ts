import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test, expect, type APIResponse } from "@playwright/test";

test("custom prelabel requires an approved preview and automatically freezes its completed dataset", async ({ page }) => {
  test.skip(!process.env.CVAT_PRELABEL_AUTH || !process.env.CVAT_PRELABEL_ENDPOINT,
    "Requires an isolated Hub, real S3 and an OpenAI vision endpoint");
  test.setTimeout(300_000);
  page.setDefaultTimeout(30_000);
  const auth: { base_url: string; token: string; hub_key?: string } = JSON.parse(readFileSync(process.env.CVAT_PRELABEL_AUTH!, "utf8"));
  const headers: Record<string, string> = { Authorization: `Token ${auth.token}` };
  if (auth.hub_key) headers["X-API-Key"] = auth.hub_key;
  await page.context().route(`${new URL(auth.base_url).origin}/**`, route =>
    route.continue({ headers: { ...route.request().headers(), ...headers } }));
  const hub = `${auth.base_url}/api/dataset-hub/v1`;
  const datasetId = randomUUID();
  const root = `${hub}/datasets/${datasetId}`;
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  async function checked(response: APIResponse, expected: number): Promise<APIResponse> {
    expect(response.status(), await response.text()).toBe(expected);
    return response;
  }
  type Preview = { preview_id: string; result: {
    regions: { label: string }[]; timings: { endpoint_ms: number }; truncated: boolean;
  } };
  async function completedPreview(response: APIResponse): Promise<Preview> {
    expect(response.status(), await response.text()).toBe(200);
    const ticket: { preview_id: string } = await response.json();
    const path = `${root}/prelabel/preview/${ticket.preview_id}`;
    await expect.poll(async () => {
      const state: { status: string; error_msg: string | null } = await (await checked(
        await page.request.get(path, { headers }), 200)).json();
      if (state.status === "failed") throw new Error(state.error_msg ?? "Preview failed without a reason");
      return state.status;
    }, { timeout: 120_000 }).toBe("done");
    return (await checked(await page.request.get(path, { headers }), 200)).json();
  }
  await checked(await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: datasetId, slug: `prelabel-browser-${datasetId}`, pretty_name: "Prelabel endpoint integration",
    task_categories: ["object-detection"],
  } }), 201);
  try {
    await checked(await page.request.post(`${root}/prelabel/run`, { headers, data: { created_by: "legacy-client" } }), 404);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`${auth.base_url}/datasets/${datasetId}?tab=viewer`);
    const images = await page.evaluate(() => [0, 1, 2].map(index => {
      const canvas = document.createElement("canvas"); canvas.width = 1000; canvas.height = 700;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("Prelabel samples require a canvas");
      context.fillStyle = "white"; context.fillRect(0, 0, 1000, 700);
      context.fillStyle = "black"; context.font = "bold 42px sans-serif";
      context.fillText(`DATASET HUB INVOICE ${index + 1}`, 60, 100);
      context.font = "28px sans-serif";
      context.fillText(`Reference ABC-${index + 1}`, 60, 200);
      context.fillText(`Total: ${100 + index} USD`, 60, 260);
      return canvas.toDataURL("image/png").split(",")[1];
    }));
    await page.getByTestId("workspace-update-open").click();
    await page.getByTestId("workspace-update-images").setInputFiles(images.map((value, index) => ({
      name: `invoice-${index}.png`, mimeType: "image/png", buffer: Buffer.from(value, "base64"),
    })));
    const uploading = page.waitForResponse(response => response.url() === `${root}/workspace/updates` && response.request().method() === "POST");
    await page.getByTestId("workspace-update-submit").click();
    expect((await uploading).status()).toBe(200);
    await expect(page.getByTestId("workspace-update-dialog")).toHaveCount(0);
    await page.goto(`${auth.base_url}/datasets/${datasetId}?tab=labeling`);
    await expect(page.getByTestId("prelabel-pipeline-start")).toHaveCount(0);
    await page.getByTestId("prelabel-start").click();
    await expect(page.getByTestId("prelabel-endpoint-dialog")).toBeVisible();
    await page.getByTestId("prelabel-url").fill(process.env.CVAT_PRELABEL_ENDPOINT!);
    await page.getByTestId("prelabel-model").fill(process.env.CVAT_PRELABEL_MODEL ?? "chandra");
    await expect(page.getByTestId("prelabel-endpoint-start")).toBeDisabled();
    await checked(await page.request.post(`${root}/prelabel/endpoint/run`, { headers, data: { preview_id: randomUUID() } }), 409);
    const previewResponse = page.waitForResponse(response => response.url() === `${root}/prelabel/preview`);
    await page.getByTestId("prelabel-preview").click();
    const previewHttp = await previewResponse;
    expect(previewHttp.status(), await previewHttp.text()).toBe(200);
    const preview = await completedPreview(previewHttp);
    expect(preview.result.regions.length).toBeGreaterThan(0);
    expect(preview.result.timings.endpoint_ms).toBeGreaterThan(0);
    await expect(page.getByTestId("infer-box-0")).toBeVisible();
    await expect(page.getByTestId("infer-block-0")).toBeVisible();
    await page.getByTestId("infer-box-0").click();
    await expect(page.getByTestId("infer-block-0")).toHaveClass(/selected/);
    await expect(page.getByTestId("prelabel-endpoint-start")).toBeEnabled();
    await page.getByTestId("prelabel-endpoint-dialog").screenshot({ path: "/tmp/prelabel-endpoint-desktop.png" });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByTestId("prelabel-endpoint-dialog").screenshot({ path: "/tmp/prelabel-endpoint-mobile.png" });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByTestId("prelabel-url").fill(`${process.env.CVAT_PRELABEL_ENDPOINT!.replace(/\/$/, "")}/v1`);
    await expect(page.getByTestId("prelabel-endpoint-start")).toBeDisabled();
    const repreview = page.waitForResponse(response => response.url() === `${root}/prelabel/preview`);
    await page.getByTestId("prelabel-preview").click();
    const approved = await completedPreview(await repreview);
    await expect(page.getByTestId("prelabel-endpoint-start")).toBeEnabled();
    const starting = page.waitForResponse(response => response.url() === `${root}/prelabel/endpoint/run`);
    await page.getByTestId("prelabel-endpoint-start").click();
    const startedHttp = await starting;
    expect(startedHttp.status(), await startedHttp.text()).toBe(201);
    const run: { run_id: string; n_total: number } = await startedHttp.json();
    expect(run.n_total).toBe(3);
    const paused: { status: string } = await (await checked(await page.request.post(
      `${hub}/prelabel/runs/${run.run_id}/pause`, { headers }), 200)).json();
    expect(paused.status).toBe("paused");
    const duplicate: { run_id: string } = await (await checked(await page.request.post(`${root}/prelabel/endpoint/run`, {
      headers, data: { preview_id: approved.preview_id },
    }), 201)).json();
    expect(duplicate.run_id).toBe(run.run_id);
    await expect(page.getByTestId("prelabel-endpoint-dialog")).toHaveCount(0);
    await page.getByTestId("prelabel-resume").click();
    await expect.poll(async () => {
      const row: { status: string; error_msg: string | null } = await (await checked(
        await page.request.get(`${hub}/prelabel/runs/${run.run_id}`, { headers }), 200)).json();
      if (row.status === "failed") throw new Error(row.error_msg ?? "Prelabel failed without a reason");
      return row.status;
    }, { timeout: 120_000 }).toBe("done");
    const finished: { n_done: number; n_failed: number; dataset_version: string; annotation_set_id: string } =
      await (await checked(await page.request.get(`${hub}/prelabel/runs/${run.run_id}`, { headers }), 200)).json();
    expect(finished.n_done).toBe(3); expect(finished.n_failed).toBe(0);
    expect(finished.dataset_version).toBe(`prelabel-${run.run_id}`);
    const versions: { dataset_version: string; member_count: number }[] = await (await checked(
      await page.request.get(`${root}/versions`, { headers }), 200)).json();
    expect(versions).toHaveLength(1);
    expect(versions[0].dataset_version).toBe(finished.dataset_version);
    expect(versions[0].member_count).toBe(3);
    const replay = await checked(await page.request.post(`${hub}/prelabel/runs/${run.run_id}/release`, {
      headers, data: { dataset_version: finished.dataset_version, created_by: "integration" },
    }), 201);
    expect((await replay.json()).dataset_version).toBe(finished.dataset_version);
    const members = await checked(await page.request.get(`${root}/versions/${finished.dataset_version}/members`, { headers }), 200);
    const frozen: { items: { annotation_set_ids: string[] }[] } = await members.json();
    expect(frozen.items).toHaveLength(3);
    for (const member of frozen.items) expect(member.annotation_set_ids).toContain(finished.annotation_set_id);
    await expect(page.getByTestId("prelabel-start")).toBeEnabled();
    await page.getByTestId("prelabel-start").click();
    await page.locator("#prelabel-max-tokens").fill("32");
    const cutResponse = page.waitForResponse(response => response.url() === `${root}/prelabel/preview`);
    await page.getByTestId("prelabel-preview").click();
    const cutHttp = await cutResponse;
    expect(cutHttp.status(), await cutHttp.text()).toBe(200);
    const cut = await completedPreview(cutHttp);
    expect(cut.result.truncated).toBe(true);
    await expect(page.getByTestId("prelabel-preview-truncated")).toBeVisible();
    await expect(page.getByTestId("prelabel-endpoint-start")).toBeDisabled();
    await checked(await page.request.post(`${root}/prelabel/endpoint/run`, {
      headers, data: { preview_id: cut.preview_id },
    }), 422);
    await page.locator("#prelabel-max-tokens").fill("8192");
    const cancelPreviewResponse = page.waitForResponse(response => response.url() === `${root}/prelabel/preview`);
    await page.getByTestId("prelabel-preview").click();
    const cancellationPreview = await completedPreview(await cancelPreviewResponse);
    const cancellable: { run_id: string } = await (await checked(await page.request.post(`${root}/prelabel/endpoint/run`, {
      headers, data: { preview_id: cancellationPreview.preview_id },
    }), 201)).json();
    const cancelled: { status: string } = await (await checked(await page.request.post(
      `${hub}/prelabel/runs/${cancellable.run_id}/cancel`, { headers }), 200)).json();
    expect(cancelled.status).toBe("cancelled");
    await checked(await page.request.post(`${hub}/prelabel/runs/${cancellable.run_id}/resume`, { headers }), 409);
    expect(await (await checked(await page.request.get(`${root}/versions`, { headers }), 200)).json()).toHaveLength(1);
    expect(errors).toEqual([]);
  } finally {
    const removed = await page.request.delete(root, { headers });
    expect(removed.status(), await removed.text()).toBe(204);
  }
});
