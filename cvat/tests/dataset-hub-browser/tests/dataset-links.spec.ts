import { appendFileSync, readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test, expect } from "@playwright/test";

test("synthetic metadata and dataset provenance persist with access control", async ({ page, browser, baseURL }) => {
  test.skip(process.env.CVAT_CLOUD_TEST !== "1", "Uses disposable datasets on the live Hub");
  test.setTimeout(180_000);
  page.setDefaultTimeout(30_000);
  await page.setViewportSize({ width: 1440, height: 1000 });
  const credentials: { username: string; password: string } = JSON.parse(readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"));
  if (typeof credentials.username !== "string" || typeof credentials.password !== "string") throw new Error("Credentials require username and password");
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  await page.getByTestId("hub-create-dataset").click();
  const newSynthetic = page.getByTestId("dataset-new-synthetic");
  await expect(newSynthetic).not.toBeChecked();
  await newSynthetic.check();
  await expect(newSynthetic).toBeChecked();
  await newSynthetic.focus();
  await newSynthetic.press("Space");
  await expect(newSynthetic).not.toBeChecked();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Authenticated session requires a CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value, Referer: page.url() };
  const hub = "/api/dataset-hub/v1";
  const ids = [randomUUID(), randomUUID(), randomUUID()];
  const createdIds: string[] = [];
  const [synthetic, original, secondary] = ids;
  const username = `links-viewer-${randomUUID().slice(0, 8)}`;
  const password = randomUUID();
  let viewerId: string | null = null;
  const viewer = await browser.newContext({ baseURL });
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  try {
    for (const [index, id] of ids.entries()) {
      const result = await page.request.post(`${hub}/datasets`, { headers, data: {
        dataset_id: id, slug: `links-${id}`, pretty_name: index === 0 ? "Dữ liệu synthetic thử nghiệm" : `Nguồn ${index} · Tài liệu gốc tiếng Việt để kiểm tra liên kết dữ liệu`,
      } });
      expect(result.status(), await result.text()).toBe(201);
      createdIds.push(id);
    }
    const empty = await page.request.get(`${hub}/datasets/${synthetic}/links`);
    expect(empty.status(), await empty.text()).toBe(200);
    expect(await empty.json()).toEqual({ sources: [], derived: [], can_edit: true });
    await page.goto(`/datasets/${synthetic}?tab=info`);
    await page.getByTestId("dataset-info-edit").click();
    await page.getByTestId("dataset-edit-synthetic").focus();
    await page.getByTestId("dataset-edit-synthetic").press("Space");
    await expect(page.getByTestId("dataset-edit-synthetic")).toBeChecked();
    await page.getByTestId("dataset-edit-save").click();
    await expect(page.getByTestId("dataset-synthetic-status")).toContainText("Synthetic");
    await page.reload();
    await expect(page.getByTestId("dataset-synthetic-status")).toContainText("Synthetic");
    const flagged = await page.request.post(`${hub}/datasets/search`, { headers, data: { query: `links-${synthetic}`, is_synthetic: true } });
    expect(flagged.status(), await flagged.text()).toBe(200);
    expect((await flagged.json()).items.map((item: { dataset_id: string }) => item.dataset_id)).toEqual([synthetic]);
    await page.getByTestId("dataset-link-open").click();
    for (const id of [original, secondary]) {
      await page.getByTestId("dataset-link-search").fill(`links-${id}`);
      await page.getByTestId("dataset-link-search-submit").click();
      await page.getByTestId(`dataset-link-add-${id}`).click();
      await expect(page.getByTestId(`dataset-source-${id}`)).toBeVisible();
    }
    await page.getByTestId("dataset-link-open").click();
    await page.getByTestId("dataset-links-panel").scrollIntoViewIfNeeded();
    await page.screenshot({ path: "../../../.state/dataset-links-desktop.png", animations: "disabled" });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByTestId("dataset-links-panel").scrollIntoViewIfNeeded();
    const panel = await page.getByTestId("dataset-links-panel").boundingBox();
    if (!panel) throw new Error("Links panel requires visible bounds");
    expect(panel.x).toBeGreaterThanOrEqual(0);
    expect(panel.x + panel.width).toBeLessThanOrEqual(390);
    await page.screenshot({ path: "../../../.state/dataset-links-mobile.png", animations: "disabled" });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByTestId(`dataset-source-${original}`).getByRole("link").click();
    await expect(page.getByTestId(`dataset-derived-${synthetic}`)).toBeVisible();
    await page.getByTestId(`dataset-derived-${synthetic}`).getByRole("link").click();
    await page.getByTestId(`dataset-unlink-${secondary}`).click();
    await expect(page.getByTestId(`dataset-source-${secondary}`)).toHaveCount(0);
    await expect(page.getByTestId(`dataset-source-${original}`)).toBeVisible();
    await page.reload();
    await expect(page.getByTestId(`dataset-source-${original}`)).toBeVisible();
    const duplicate = await page.request.post(`${hub}/datasets/${synthetic}/links`, { headers, data: { source_dataset_id: original } });
    expect(duplicate.status()).toBe(409);
    const self = await page.request.post(`${hub}/datasets/${synthetic}/links`, { headers, data: { source_dataset_id: synthetic } });
    expect(self.status()).toBe(422);
    const cycle = await page.request.post(`${hub}/datasets/${original}/links`, { headers, data: { source_dataset_id: synthetic } });
    expect(cycle.status()).toBe(409);
    const concurrent = await Promise.all([
      page.request.post(`${hub}/datasets/${original}/links`, { headers, data: { source_dataset_id: secondary } }),
      page.request.post(`${hub}/datasets/${secondary}/links`, { headers, data: { source_dataset_id: original } }),
    ]);
    expect(concurrent.map((response) => response.status()).sort()).toEqual([201, 409]);

    const account = await page.request.post(`${hub}/admin/users`, { headers, data: { username, password, display_name: username, is_admin: false, email: "" } });
    expect(account.status(), await account.text()).toBe(201);
    const identity: { user_id: string } = await account.json();
    if (typeof identity.user_id !== "string") throw new Error("Created account requires user_id");
    viewerId = identity.user_id;
    appendFileSync(new URL("../../../../.state/dataset-links-viewers.jsonl", import.meta.url), JSON.stringify({ user_id: viewerId, username }) + "\n");
    const share = await page.request.put(`${hub}/datasets/${synthetic}/members`, { headers, data: { display_name: username, role: "viewer" } });
    expect(share.status(), await share.text()).toBe(200);
    const login = await viewer.request.post("/api/auth/login", { data: { username, password } });
    expect(login.status(), await login.text()).toBe(200);
    const viewerCsrf = (await viewer.cookies()).find((cookie) => cookie.name === "csrftoken");
    if (!viewerCsrf || !baseURL) throw new Error("Viewer session requires CSRF and base URL");
    const viewerHeaders = { "X-CSRFToken": viewerCsrf.value, Referer: baseURL };
    const hidden = await viewer.request.get(`${hub}/datasets/${synthetic}/links`);
    expect(hidden.status(), await hidden.text()).toBe(200);
    expect(await hidden.json()).toEqual({ sources: [], derived: [], can_edit: false });
    const denied = await viewer.request.delete(`${hub}/datasets/${synthetic}/links/${original}`, { headers: viewerHeaders });
    expect(denied.status(), await denied.text()).toBe(403);
    const editor = await page.request.put(`${hub}/datasets/${synthetic}/members`, { headers, data: { display_name: username, role: "editor" } });
    expect(editor.status()).toBe(200);
    const forbiddenSource = await viewer.request.post(`${hub}/datasets/${synthetic}/links`, { headers: viewerHeaders, data: { source_dataset_id: original } });
    expect(forbiddenSource.status(), await forbiddenSource.text()).toBe(403);
    const sourceAccess = await page.request.put(`${hub}/datasets/${secondary}/members`, { headers, data: { display_name: username, role: "viewer" } });
    expect(sourceAccess.status()).toBe(200);
    const permitted = await viewer.request.post(`${hub}/datasets/${synthetic}/links`, { headers: viewerHeaders, data: { source_dataset_id: secondary } });
    expect(permitted.status(), await permitted.text()).toBe(201);
    expect((await permitted.json()).sources.map((item: { dataset_id: string }) => item.dataset_id)).toEqual([secondary]);
    const unlinked = await viewer.request.delete(`${hub}/datasets/${synthetic}/links/${secondary}`, { headers: viewerHeaders });
    expect(unlinked.status(), await unlinked.text()).toBe(200);
    expect((await unlinked.json()).sources).toEqual([]);
    const preserved = await page.request.get(`${hub}/datasets/${secondary}`);
    expect(preserved.status()).toBe(200);
    const trash = await page.request.post(`${hub}/datasets/${original}/trash`, { headers });
    expect(trash.status()).toBe(200);
    const hiddenTrash = await page.request.get(`${hub}/datasets/${synthetic}/links`);
    expect((await hiddenTrash.json()).sources).toEqual([]);
    const restore = await page.request.post(`${hub}/datasets/${original}/restore`, { headers });
    expect(restore.status()).toBe(200);
    const recovered = await page.request.get(`${hub}/datasets/${synthetic}/links`);
    expect((await recovered.json()).sources.map((item: { dataset_id: string }) => item.dataset_id)).toEqual([original]);
    expect(errors).toEqual([]);
  } finally {
    await viewer.close();
    for (const id of createdIds) {
      const deleted = await page.request.delete(`${hub}/datasets/${id}`, { headers });
      expect(deleted.status(), await deleted.text()).toBe(204);
    }
    if (viewerId !== null) {
      const disabled = await page.request.delete(`${hub}/admin/users/${viewerId}`, { headers });
      expect(disabled.status(), await disabled.text()).toBe(204);
    }
  }
});
