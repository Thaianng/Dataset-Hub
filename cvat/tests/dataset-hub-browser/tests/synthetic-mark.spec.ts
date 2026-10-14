import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test, expect } from "@playwright/test";
import type { DatasetResponse } from "../../../cvat-ui/src/components/dataset-hub/api/types";

test("synthetic switches initialize metadata and expose the dataset view", async ({ page }, testInfo) => {
  test.skip(!process.env.CVAT_SYNTHETIC_MARK_FIXTURE, "Requires a private connector fixture and live S3");
  test.setTimeout(180_000);
  page.setDefaultTimeout(20_000);
  const fixture: { base_url: string; token: string } = JSON.parse(readFileSync(process.env.CVAT_SYNTHETIC_MARK_FIXTURE!, "utf8"));
  if (typeof fixture.base_url !== "string" || typeof fixture.token !== "string") throw new Error("Synthetic fixture requires base_url and token");
  const headers = { Authorization: `${fixture.token.includes(".") ? "Bearer" : "Token"} ${fixture.token}` };
  const hub = `${fixture.base_url}/api/dataset-hub/v1`;
  await page.context().route(`${new URL(fixture.base_url).origin}/**`, (route) => route.continue({ headers: { ...route.request().headers(), ...headers } }));
  const owned: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const id = randomUUID();
  const created = await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: id, slug: `synthetic-switch-${id}`, pretty_name: "Synthetic switch test", metadata: { keep: { value: 1 } },
  } });
  expect(created.status(), await created.text()).toBe(201);
  owned.push(id);
  try {
    const upload = await page.request.post(`${hub}/uploads/direct`, { headers, multipart: {
      dataset_id: id, source_system: "synthetic-mark-test", expand_archives: "false",
      files: { name: "page.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAFAAAAA8CAIAAAB+RarbAAAAY0lEQVR4nO3PQRHAIADAMOCNR5yhdS62uy5R0M597viT9XXA2wzXGa4zXGe4znCd4TrDdYbrDNcZrjNcZ7jOcJ3hOsN1husM1xmuM1xnuM5wneE6w3WG6wzXGa4zXGe4znDdA+9tAYGV1vKTAAAAAElFTkSuQmCC", "base64") },
    } });
    expect(upload.status(), await upload.text()).toBe(200);
    const landing: { items: { landing_key: string; original_name: string }[] } = await upload.json();
    expect(landing.items).toHaveLength(1);
    const commit = await page.request.post(`${hub}/ingest/commit`, { headers, data: {
      batch_id: randomUUID(), dataset_id: id, source_system: "synthetic-mark-test",
      items: landing.items.map(({ landing_key, original_name }) => ({ landing_key, original_name })),
    } });
    expect(commit.status(), await commit.text()).toBe(200);
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`${fixture.base_url}/datasets/${id}?tab=info`);
    await expect(page.getByTestId("dataset-info-edit")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByTestId("dataset-tab-synthetic")).toHaveCount(0);
    await page.getByTestId("dataset-info-edit").click();
    await page.getByTestId("dataset-edit-synthetic").check();
    const marking = page.waitForResponse((response) => response.url() === `${hub}/datasets/${id}` && response.request().method() === "PATCH");
    await page.getByTestId("dataset-edit-save").click();
    const markedResponse = await marking;
    expect(markedResponse.status()).toBe(200);
    const marked: DatasetResponse = await markedResponse.json();
    expect(marked.is_synthetic).toBe(true);
    expect(marked.metadata.keep).toEqual({ value: 1 });
    expect(marked.metadata.synthetic).toEqual(expect.objectContaining({ source: "dataset-hub", name: "Synthetic switch test", forms: [] }));
    await page.getByTestId("dataset-tab-synthetic").click();
    await expect(page.getByTestId("synthetic-manual-notice")).toBeVisible();
    await expect(page.getByTestId("synthetic-page-count")).toHaveText("1");
    await expect(page.getByTestId("synthetic-forms-empty")).toBeVisible();
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 1000 });
      const bounds = await page.getByTestId("synthetic-tab").boundingBox();
      if (!bounds) throw new Error("Marked synthetic dataset requires visible tab bounds");
      expect.soft(bounds.x).toBeGreaterThanOrEqual(0);
      expect.soft(bounds.x + bounds.width).toBeLessThanOrEqual(width);
      await page.getByTestId("synthetic-manual-notice").scrollIntoViewIfNeeded();
      await page.screenshot({ path: testInfo.outputPath(`synthetic-mark-${width}.png`), animations: "disabled" });
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.reload();
    await expect(page.getByTestId("synthetic-page-count")).toHaveText("1");
    await page.getByTestId("dataset-tab-info").click();
    await page.getByTestId("dataset-info-edit").click();
    await page.getByTestId("dataset-edit-synthetic").uncheck();
    const unmarking = page.waitForResponse((response) => response.url() === `${hub}/datasets/${id}` && response.request().method() === "PATCH");
    await page.getByTestId("dataset-edit-save").click();
    const unmarkedResponse = await unmarking;
    expect(unmarkedResponse.status()).toBe(200);
    const unmarked: DatasetResponse = await unmarkedResponse.json();
    expect(unmarked.is_synthetic).toBe(false);
    expect(unmarked.metadata).toEqual(marked.metadata);
    await expect(page.getByTestId("dataset-tab-synthetic")).toHaveCount(0);

    await page.getByTestId("hub-create-dataset").click();
    await page.getByTestId("dataset-new-name").fill(`Synthetic create ${randomUUID()}`);
    await page.getByTestId("dataset-new-synthetic").check();
    await page.getByTestId("dataset-new-next").click();
    await page.getByTestId("task-card-object-detection").click();
    const creating = page.waitForResponse((response) => response.url() === `${hub}/datasets` && response.request().method() === "POST");
    await page.getByTestId("dataset-new-create").click();
    const newResponse = await creating;
    expect(newResponse.status()).toBe(201);
    const fresh: DatasetResponse = await newResponse.json();
    expect(typeof fresh.dataset_id).toBe("string");
    owned.push(fresh.dataset_id);
    expect(fresh.is_synthetic).toBe(true);
    expect(fresh.metadata.synthetic).toEqual(expect.objectContaining({ source: "dataset-hub", name: fresh.pretty_name }));
    await page.goto(`${fixture.base_url}/datasets/${fresh.dataset_id}?tab=synthetic`);
    await expect(page.getByTestId("synthetic-manual-notice")).toBeVisible();
    await expect(page.getByTestId("synthetic-page-count")).toHaveText("0");
    expect(errors).toEqual([]);
  } finally {
    for (const datasetId of owned) {
      const deleted = await page.request.delete(`${hub}/datasets/${datasetId}`, { headers });
      expect(deleted.status(), await deleted.text()).toBe(204);
    }
  }
});
