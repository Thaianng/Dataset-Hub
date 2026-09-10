import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test, expect } from "@playwright/test";

test("header pages support account creation, trash restore and dataset setup without prelabel configuration", async ({ page, browser }) => {
  const credentials: { username: string; password: string } = JSON.parse(
    readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"),
  );
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-accounts")).toBeVisible();
  await page.getByTestId("header-user-menu").click();
  const downloadPromise = page.waitForEvent("download");
  await page.getByTestId("hub-download-cli").click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^dataset_hub_cli-.*\.whl$/);
  expect(await download.failure()).toBeNull();
  await page.getByTestId("workspace-switch").click();
  await expect(page).toHaveURL(/\/projects/);
  await expect(page.getByTestId("hub-home")).toBeVisible();
  await page.getByTestId("workspace-switch").click();
  await expect(page).toHaveURL(/\/datasets/);
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Login did not issue a CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value };
  const hub = "/api/dataset-hub/v1";
  for (const method of ["GET", "PUT"]) {
    const response = await page.request.fetch(`${hub}/admin/prelabel-config`, { method, headers, data: {} });
    expect(response.status()).toBe(404);
  }
  await page.getByTestId("hub-accounts").click();
  await expect(page.getByTestId("AdminUsersPage")).toBeVisible();
  await expect(page.locator(".user-directory-row").first()).toBeVisible();
  await page.screenshot({ path: "../../../.state/header-accounts.png", animations: "disabled" });
  await page.getByTestId("account-create-open").click();
  await expect(page.getByTestId("account-username")).toBeVisible();
  await page.locator(".ant-modal-content").screenshot({ path: "../../../.state/header-account-form.png" });
  const username = `ui-account-${randomUUID().slice(0, 8)}`;
  await page.getByTestId("account-display-name").fill(username);
  await page.getByTestId("account-username").click();
  await page.getByTestId("account-username").pressSequentially(username);
  const password = `Test-${randomUUID()}`;
  await page.getByTestId("account-password").fill(password);
  const userResponsePromise = page.waitForResponse((response) => response.url().endsWith("/v1/admin/users") && response.request().method() === "POST");
  await page.getByTestId("account-create-submit").click();
  const userResponse = await userResponsePromise;
  expect(userResponse.status()).toBe(201);
  const user: { user_id: string; api_key: string } = await userResponse.json();
  try {
    await expect(page.getByTestId("account-created-api-key")).toBeVisible();
    expect(await page.getByTestId("account-created-api-key").inputValue() === user.api_key).toBe(true);
    await expect(page.getByTestId("account-created-done")).toBeVisible();
    await page.getByTestId("account-created-done").click();
    await page.getByTestId(`account-api-key-${user.user_id}`).click();
    await page.getByTestId("account-api-key-confirm").click();
    await expect(page.getByTestId("account-api-key-value")).toBeVisible();
    const regenerated = await page.getByTestId("account-api-key-value").inputValue();
    expect(regenerated.startsWith("dh_") && regenerated !== user.api_key).toBe(true);
    await page.getByTestId("account-api-key-done").click();
    const standardContext = await browser.newContext();
    try {
      const standardPage = await standardContext.newPage();
      await standardPage.goto(new URL("/auth/login?next=/datasets", page.url()).href);
      await standardPage.locator("#credential").fill(username);
      await standardPage.locator("#password").fill(password);
      await standardPage.locator('button[type="submit"]').click();
      await expect(standardPage.getByTestId("hub-create-dataset")).toBeVisible();
      await expect(standardPage.getByTestId("hub-notifications-bell")).toHaveCount(0);
      await expect(standardPage.getByTestId("hub-accounts")).toHaveCount(0);
      await standardPage.goto(new URL("/profile#security", page.url()).href);
      await expect(standardPage.getByTestId("profile-hub-api-key")).toBeVisible();
      await expect(standardPage.getByTestId("profile-manage-accounts")).toHaveCount(0);
      await expect(standardPage.getByTestId("profile-api-key-accounts")).toHaveCount(0);
      await standardPage.goto(new URL("/projects", page.url()).href);
      await expect(standardPage.getByTestId("hub-home")).toBeVisible();
      await expect(standardPage.getByTestId("hub-accounts")).toHaveCount(0);
      expect((await standardPage.request.get(new URL(`${hub}/admin/version-reviews?offset=0&limit=20`, page.url()).href)).status()).toBe(403);
    } finally { await standardContext.close(); }
    await expect(page.getByTestId("account-created-done")).not.toBeVisible();
    await page.getByTestId("account-create-open").click();
    await page.getByTestId("account-display-name").fill(username);
    await page.getByTestId("account-username").fill(username + "-duplicate");
    await page.getByTestId("account-password").fill(`Test-${randomUUID()}`);
    const conflict = page.waitForResponse((response) => response.url().endsWith("/v1/admin/users") && response.request().method() === "POST");
    await page.getByTestId("account-create-submit").click();
    expect((await conflict).status()).toBe(409);
    await expect(page.locator(".user-form-error[role=alert]")).toContainText("Tên hiển thị đã tồn tại");
    await page.screenshot({ path: "../../../.state/account-conflict-fixed.png" });
    await page.getByRole("button", { name: "Close", exact: true }).click();
  } finally {
    expect((await page.request.delete(`${hub}/admin/users/${user.user_id}`, { headers })).status()).toBe(204);
  }
  const datasetId = randomUUID();
  expect((await page.request.post(`${hub}/datasets`, { headers, data: {
    dataset_id: datasetId, slug: `ui-trash-${datasetId}`, pretty_name: "UI trash test",
  } })).status()).toBe(201);
  try {
    expect((await page.request.post(`${hub}/datasets/${datasetId}/trash`, { headers })).status()).toBe(200);
    await page.getByTestId("hub-trash").click();
    await expect(page.getByTestId(`trash-restore-${datasetId}`)).toBeVisible();
    await page.screenshot({ path: "../../../.state/header-trash.png" });
    await page.getByTestId(`trash-restore-${datasetId}`).click();
    await expect(page.getByTestId(`trash-restore-${datasetId}`)).not.toBeVisible();
  } finally {
    expect((await page.request.delete(`${hub}/datasets/${datasetId}`, { headers })).status()).toBe(204);
  }
  await page.getByTestId("hub-create-dataset").click();
  await expect(page.getByTestId("dataset-new-next")).toBeDisabled();
  await page.getByTestId("dataset-new-name").fill("UI setup preview");
  await page.getByTestId("dataset-new-slug").fill("ui-setup-preview");
  await page.screenshot({ path: "../../../.state/header-create-dataset.png" });
  await page.getByTestId("dataset-new-next").click();
  await expect(page.getByTestId("create-step-task")).toHaveAttribute("aria-current", "step");
  await page.getByTestId("create-step-meta").click();
  await expect(page.getByTestId("dataset-new-name")).toHaveValue("UI setup preview");
  await page.setViewportSize({ width: 1024, height: 800 });
  await page.screenshot({ path: "../../../.state/header-create-narrow.png" });
  await page.goto("/admin/prelabel");
  await expect(page.locator(".prelabel-config-page")).toHaveCount(0);
  expect(errors).toEqual([]);
});
