import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

test.use({ actionTimeout: 10_000 });

test("local login, account creation, password changes and logout work without Keycloak", async ({ page }) => {
  const path = process.env.CVAT_NATIVE_AUTH_FIXTURE;
  test.skip(!path, "Requires administrator access on an isolated local-auth deployment");
  test.setTimeout(120_000);
  const fixture: { base_url: string; api_key: string } = JSON.parse(readFileSync(path!, "utf8"));
  if (!fixture.base_url || typeof fixture.base_url !== "string" || !fixture.api_key || typeof fixture.api_key !== "string") {
    throw new Error("CVAT_NATIVE_AUTH_FIXTURE requires base_url and api_key");
  }
  const base = new URL(fixture.base_url).origin;
  const headers = { "X-API-Key": fixture.api_key };
  const username = `native-auth-${randomUUID()}`;
  const password = `Aa!${randomUUID()}`;
  const changedPassword = `Bb!${randomUUID()}`;
  const resetPassword = `Cc!${randomUUID()}`;
  const errors: string[] = [];
  const ssoRequests: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    if (request.url().includes("/oidc/keycloak/")) ssoRequests.push(request.url());
  });
  let userId: string | null = null;
  try {
    const created = await page.request.post(`${base}/v1/admin/users`, { headers, data: {
      username, display_name: username, password, email: "", is_admin: false, is_annotator: true,
    } });
    expect(created.status()).toBe(201);
    const account: { user_id: string; api_key: string | null } = await created.json();
    expect(typeof account.user_id).toBe("string");
    userId = account.user_id;
    expect(account.api_key).toBeNull();
    expect((await page.request.get(`${base}/api/auth/oidc/keycloak/login/`)).status()).toBe(404);
    await page.goto(`${base}/auth/login?next=/jobs`);
    await expect(page.locator("#credential")).toBeVisible();
    await expect(page.getByTestId("login-keycloak")).toHaveCount(0);
    await page.locator("#credential").fill(username);
    await page.locator("#password").fill(password);
    const loginResponse = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/auth/login" &&
      response.request().method() === "POST", { timeout: 10_000 });
    await page.locator('button[type="submit"]').click();
    const login = await loginResponse;
    expect(login.status()).toBe(200);
    const token: { key: string } = await login.json();
    if (typeof token.key !== "string" || !token.key) throw new Error("Local login did not return a token");
    await expect(page.getByTestId("annotator-my-jobs")).toBeVisible();
    const changed = await page.request.post(`${base}/api/auth/password/change`, {
      headers: { Authorization: `Token ${token.key}` },
      data: { old_password: password, new_password1: changedPassword, new_password2: changedPassword },
    });
    expect(changed.status()).toBe(200);
    await page.goto(`${base}/auth/logout?mode=switch&next=/jobs`);
    await expect(page).toHaveURL(/\/auth\/login\?next=%2Fjobs$/, { timeout: 20_000 });
    await expect(page.locator("#credential")).toBeVisible();
    expect(ssoRequests).toEqual([]);
    expect((await page.request.post(`${base}/api/auth/login`, { data: { username, password } })).status()).toBe(400);
    const reset = await page.request.post(`${base}/v1/admin/users/${userId}/password-login`, {
      headers, data: { username, password: resetPassword, email: "" },
    });
    expect(reset.status()).toBe(204);
    await page.locator("#credential").fill(username);
    await page.locator("#password").fill(resetPassword);
    await page.locator('button[type="submit"]').click();
    await expect(page.getByTestId("annotator-my-jobs")).toBeVisible();
    await page.goto(`${base}/auth/logout`);
    await expect(page).toHaveURL(/\/auth\/login$/, { timeout: 20_000 });
    await expect(page.locator("#credential")).toBeVisible();
    expect(ssoRequests).toEqual([]);
    expect(errors).toEqual([]);
  } finally {
    if (userId !== null) {
      expect((await page.request.delete(`${base}/v1/admin/users/${userId}`, { headers })).status()).toBe(204);
    }
  }
});
