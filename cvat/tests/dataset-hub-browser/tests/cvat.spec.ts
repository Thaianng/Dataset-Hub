import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test, expect } from "@playwright/test";

const credentials: { username: string; password: string; dataset_id: string } = JSON.parse(
  readFileSync(new URL("../../../../.state/cvat-e2e.json", import.meta.url), "utf8"),
);

test("CVAT login opens Dataset Hub and the dataset labeling tool", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (response) => {
    const path = new URL(response.url()).pathname;
    if (response.status() >= 500 && /^\/api\/(dataset-hub|tasks|jobs|labels|auth)(\/|$)/.test(path)) {
      errors.push(`${response.status()} ${response.url()}`);
    }
  });
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page).toHaveURL("http://localhost:8086/datasets");
  await expect(page.getByTestId(`dataset-open-${credentials.dataset_id}`)).toBeVisible();
  await page.evaluate(() => document.documentElement.setAttribute("data-hub-spa", "ready"));
  await page.getByTestId(`dataset-open-${credentials.dataset_id}`).click();
  for (const tab of ["sources", "versions", "activity", "members", "info", "viewer", "labeling", "annotations"]) {
    await page.getByTestId(`dataset-tab-${tab}`).click();
    await expect(page).toHaveURL(new RegExp(`tab=${tab}`));
  }
  await page.getByTestId("labeling-work-tab").click();
  await expect(page.getByTestId("cvat-provision")).toBeVisible();
  await page.screenshot({ path: "../../../.state/dataset-hub-cvat-labeling.png", fullPage: true });
  await page.locator('[data-testid^="cvat-open-"]').first().click();
  await expect(page).toHaveURL(/\/tasks\/\d+$/);
  await expect(page.getByTestId("hub-home")).toBeVisible();
  const taskId = page.url().split("/").pop();
  const jobsResponse = await page.request.get(`/api/jobs?task_id=${taskId}`);
  expect(jobsResponse.status()).toBe(200);
  const jobs: { results: { id: number }[] } = await jobsResponse.json();
  expect(jobs.results.length).toBeGreaterThan(0);
  await page.locator(`a[href="/tasks/${taskId}/jobs/${jobs.results[0].id}"]`).click();
  await expect(page.locator("#cvat_canvas_content")).toBeVisible();
  await page.screenshot({ path: "../../../.state/dataset-hub-cvat-job.png", fullPage: true });
  await page.getByTestId("hub-home").click();
  await expect(page).toHaveURL("http://localhost:8086/datasets");
  await expect(page.getByTestId(`dataset-open-${credentials.dataset_id}`)).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-hub-spa", "ready");
  expect(errors).toEqual([]);
});

test("admin enables password login for a token-only Hub account", async ({ page, browser }) => {
  const admin: { username: string; password: string } = JSON.parse(
    readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"),
  );
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(admin.username);
  await page.locator("#password").fill(admin.password);
  await page.locator('button[type="submit"]').click();
  await expect(page).toHaveURL("http://localhost:8086/datasets");
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("CVAT login did not issue a CSRF cookie");
  const username = `legacy-${randomUUID().slice(0, 12)}`;
  const password = randomUUID();
  const createdResponse = await page.request.post("/api/dataset-hub/v1/admin/users", {
    headers: { "X-CSRFToken": csrf.value }, data: { display_name: username, is_admin: false },
  });
  expect(createdResponse.status()).toBe(201);
  const created: { user_id: string; api_key: string } = await createdResponse.json();
  const userContext = await browser.newContext();
  try {
    await page.goto("/admin/users");
    await page.getByTestId(`setup-login-${created.user_id}`).click();
    await expect(page.getByTestId("existing-account-username")).toHaveValue(username);
    await page.getByTestId("existing-account-password").fill(password);
    const enabled = page.waitForResponse((response) => response.url().endsWith(`/admin/users/${created.user_id}/password-login`));
    await page.getByTestId("existing-account-enable-login").click();
    expect((await enabled).status()).toBe(204);
    await expect(page.getByTestId("existing-account-enable-login")).not.toBeVisible();
    const userPage = await userContext.newPage();
    await userPage.goto("http://localhost:8086/auth/login?next=/datasets");
    await userPage.locator("#credential").fill(username);
    await userPage.locator("#password").fill(password);
    await userPage.locator('button[type="submit"]').click();
    await expect(userPage).toHaveURL("http://localhost:8086/datasets");
    const identity = await userContext.request.get("http://localhost:8086/api/dataset-hub/v1/me");
    expect(identity.status()).toBe(200);
    expect((await identity.json()).user_id).toBe(created.user_id);
    const tokenIdentity = await userContext.request.get("http://localhost:8086/v1/me", { headers: { "X-API-Key": created.api_key } });
    expect(tokenIdentity.status()).toBe(200);
    expect((await tokenIdentity.json()).user_id).toBe(created.user_id);
  } finally {
    await userContext.close();
    const disabled = await page.request.delete(`/api/dataset-hub/v1/admin/users/${created.user_id}`, { headers: { "X-CSRFToken": csrf.value } });
    expect(disabled.status()).toBe(204);
  }
});
