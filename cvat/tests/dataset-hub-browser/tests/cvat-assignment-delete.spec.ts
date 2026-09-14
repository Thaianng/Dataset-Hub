import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";

test("Hub reconciles external CVAT deletion and deletes an assignment without deleting data", async ({ page }) => {
  test.setTimeout(180_000);
  const credentials: { username: string; password: string } = JSON.parse(
    readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"),
  );
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("CVAT login did not issue a CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value };
  const hub = "/api/dataset-hub/v1";
  const datasetId = randomUUID();
  const datasetPath = `${hub}/datasets/${datasetId}`;
  expect((await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: datasetId,
    slug: `assignment-delete-${datasetId}`,
    pretty_name: "Assignment deletion test",
  } })).status()).toBe(201);
  try {
    const uploaded = await page.request.post(`${hub}/uploads/direct`, { headers, multipart: {
      dataset_id: datasetId,
      source_system: "assignment-delete-test",
      expand_archives: "false",
      files: {
        name: "page.png",
        mimeType: "image/png",
        buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAFAAAAA8CAIAAAB+RarbAAAAY0lEQVR4nO3PQRHAIADAMOCNR5yhdS62uy5R0M597viT9XXA2wzXGa4zXGe4znCd4TrDdYbrDNcZrjNcZ7jOcJ3hOsN1husM1xmuM1xnuM5wneE6w3WG6wzXGa4zXGe4znDdA+9tAYGV1vKTAAAAAElFTkSuQmCC", "base64"),
      },
    } });
    expect(uploaded.status()).toBe(200);
    const landing: { items: { landing_key: string; original_name: string }[] } = await uploaded.json();
    const committed = await page.request.post(`${hub}/ingest/commit`, { headers, data: {
      batch_id: randomUUID(),
      dataset_id: datasetId,
      source_system: "assignment-delete-test",
      items: landing.items.map(({ landing_key, original_name }) => ({ landing_key, original_name })),
    } });
    expect(committed.status(), await committed.text()).toBe(200);
    const digest: string = (await committed.json()).items[0].content_sha256;
    const provision = async (): Promise<{ task_id: number; project_id: number }[]> => {
      const response = await page.request.post(`${datasetPath}/cvat/provision`, {
        headers,
        data: { task: "object-detection", labels: ["object"], capacity: 10 },
        timeout: 90_000,
      });
      expect(response.status(), await response.text()).toBe(201);
      return response.json();
    };
    const initial = await provision();
    expect(initial).toHaveLength(1);

    expect((await page.request.delete(`/api/projects/${initial[0].project_id}`, { headers })).status()).toBe(204);
    await expect.poll(async () => (await page.request.get(`${datasetPath}/cvat/tasks`)).json(), { timeout: 30_000 }).toEqual([]);

    const recreated = await provision();
    expect(recreated).toHaveLength(1);
    expect(recreated[0].project_id).not.toBe(initial[0].project_id);
    const labelResponse = await page.request.get(`/api/labels?task_id=${recreated[0].task_id}`);
    const labelId = (await labelResponse.json()).results[0].id;
    const saved = await page.request.put(`/api/tasks/${recreated[0].task_id}/annotations`, { headers, data: {
      version: 0, tags: [], tracks: [], shapes: [{ type: "rectangle", frame: 0, label_id: labelId,
        points: [2, 3, 42, 33], occluded: false, outside: false, z_order: 0, rotation: 0, attributes: [] }],
    } });
    expect(saved.status(), await saved.text()).toBe(200);
    const frozen = await page.request.post(`${hub}/versions`, { headers, data: {
      dataset_id: datasetId, dataset_name: `assignment-delete-${datasetId}`, dataset_version: "before-delete",
      created_by: "test", selector: { dataset_id: datasetId },
    }, timeout: 120_000 });
    expect(frozen.status(), await frozen.text()).toBe(201);
    const frozenBefore = await page.request.post(`${datasetPath}/workspace/images/${digest}`, {
      headers, data: { version: "before-delete", revision: null, history_cursor: null },
    });
    expect(frozenBefore.status(), await frozenBefore.text()).toBe(200);
    const finalSaved = await page.request.patch(`/api/tasks/${recreated[0].task_id}/annotations?action=update`, { headers, data: {
      shapes: (await saved.json()).shapes.map((shape: { points: number[] }) => ({ ...shape, points: [4, 5, 44, 35] })),
    } });
    expect(finalSaved.status(), await finalSaved.text()).toBe(200);
    await expect.poll(async () => {
      const status = await page.request.get(`${hub}/cvat/tasks/${recreated[0].task_id}/sync`);
      expect(status.status()).toBe(200);
      return (await status.json()).state;
    }, { timeout: 60_000 }).toBe("synced");
    await page.goto(`/datasets/${datasetId}?tab=labeling`);
    await page.getByTestId("cvat-delete-assignment").click();
    await expect(page.getByText("Xóa phân công CVAT?")).toBeVisible();
    await page.getByTestId("cvat-delete-confirm").click();
    await expect(page.getByTestId("cvat-open-project")).toHaveCount(0);
    expect((await page.request.get(datasetPath)).status()).toBe(200);
    const frozenAfter = await page.request.post(`${datasetPath}/workspace/images/${digest}`, {
      headers, data: { version: "before-delete", revision: null, history_cursor: null },
    });
    expect(frozenAfter.status(), await frozenAfter.text()).toBe(200);
    expect((await frozenAfter.json()).labels).toEqual((await frozenBefore.json()).labels);
    expect((await page.request.delete(`${datasetPath}/cvat/assignment`, { headers })).status()).toBe(200);
    const restored = await provision();
    const restoredLabels = await page.request.get(`/api/tasks/${restored[0].task_id}/annotations`);
    expect(restoredLabels.status()).toBe(200);
    const annotations = await restoredLabels.json();
    expect(annotations.shapes).toHaveLength(1);
    expect(annotations.shapes[0].points).toEqual([4, 5, 44, 35]);
  } finally {
    await page.request.delete(datasetPath, { headers });
  }
});
