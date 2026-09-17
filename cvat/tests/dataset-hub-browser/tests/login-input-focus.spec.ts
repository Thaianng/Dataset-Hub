import { test, expect } from "@playwright/test";

test("username keeps focus when the password field appears", async ({ page }) => {
  await page.goto("/auth/login?next=/datasets");
  const username = page.locator("#credential");
  await username.click();
  await username.pressSequentially("a");
  await expect(username).toBeFocused();
  await expect(page.locator("#password")).toBeVisible();
  await username.pressSequentially("nnotator");
  await expect(username).toHaveValue("annotator");
  await expect(username).toBeFocused();
});
