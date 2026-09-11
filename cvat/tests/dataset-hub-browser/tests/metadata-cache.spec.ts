import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

test("metadata survives return navigation and identity is shared across Hub pages", async ({ page }) => {
  const credentialsPath = process.env.CVAT_CACHE_CREDENTIALS;
  if (!credentialsPath) throw new Error("CVAT_CACHE_CREDENTIALS must point to a live Hub admin fixture");
  const credentials: { username: string; password: string } = JSON.parse(
    readFileSync(credentialsPath, "utf8"),
  );
  const requests: string[] = [];
  const errors: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "GET") requests.push(new URL(request.url()).pathname);
  });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  const login = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/auth/login"
    && response.request().method() === "POST");
  await page.locator('button[type="submit"]').click();
  expect((await login).status(), "The configured Hub admin fixture must be able to log in").toBe(200);
  const first = page.locator('[data-testid^="dataset-open-"]').first();
  await expect(first).toBeVisible();
  const testId = await first.getAttribute("data-testid");
  if (testId === null) throw new Error("Dataset link is missing its test ID");
  const path = `/api/dataset-hub/v1/datasets/${testId.slice("dataset-open-".length)}`;
  await first.click();
  await expect(page.getByTestId("dataset-content-viewer")).toBeVisible();
  const metadataRequests = requests.filter((url) => url === path).length;
  expect(metadataRequests).toBe(1);
  await page.goBack();
  await page.getByTestId(testId).click();
  await expect(page.getByTestId("dataset-content-viewer")).toBeVisible();
  expect(requests.filter((url) => url === path)).toHaveLength(metadataRequests);
  await page.getByTestId("hub-accounts").click();
  await expect(page.getByTestId("AdminUsersPage")).toBeVisible();
  expect(requests.filter((url) => url === "/api/dataset-hub/v1/me")).toHaveLength(1);
  const beforeReset = requests.length;
  await page.evaluate(() => window.dispatchEvent(new Event("dataset-hub-credentials-changed")));
  await expect.poll(() => requests.slice(beforeReset).filter((url) => url === "/api/dataset-hub/v1/me").length).toBe(1);
  await expect(page.getByTestId("AdminUsersPage")).toBeVisible();
  expect(errors).toEqual([]);
});
