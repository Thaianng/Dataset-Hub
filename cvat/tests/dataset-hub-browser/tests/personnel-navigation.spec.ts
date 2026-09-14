import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";

test("personnel centralizes job setup and preserves navigation after refresh and modal close", async ({ page }) => {
  const credentials: { username: string; password: string } = JSON.parse(
    readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"),
  );
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/auth/login?next=/datasets");
  await page.locator("#credential").fill(credentials.username);
  await page.locator("#password").fill(credentials.password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId("hub-create-dataset")).toBeVisible();
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken");
  if (!csrf) throw new Error("Authenticated session must include a CSRF cookie");
  const headers = { "X-CSRFToken": csrf.value };
  const dataset = randomUUID();
  const root = `/api/dataset-hub/v1/datasets/${dataset}`;
  const created = await page.request.post("/api/dataset-hub/v1/datasets", { headers, data: {
    dataset_id: dataset, slug: `personnel-test-${dataset}`, pretty_name: "Personnel navigation",
  } });
  expect(created.status(), await created.text()).toBe(201);
  try {
    await page.goto(`/datasets/${dataset}?tab=viewer`);
    await expect(page.getByTestId("dataset-content-viewer")).toBeVisible();
    await expect(page.getByTestId("dataset-data-assignment")).toHaveCount(0);
    await page.goto(`/datasets/${dataset}?tab=labeling`);
    await expect(page.getByTestId("workforce-panel")).toBeVisible();
    await expect(page.getByTestId("cvat-provision-open")).toBeVisible();
    await page.getByTestId("workforce-jobs-tab").click();
    await expect(page).toHaveURL(/tab=members&personnel=jobs/);
    await page.getByTestId("workforce-create-jobs").click();
    await expect(page).toHaveURL(/tab=members&personnel=tasks/);
    await page.reload();
    await expect(page.getByTestId("cvat-provision-open")).toBeVisible();
    await page.getByTestId("cvat-provision-open").click();
    await expect(page.getByTestId("cvat-provision")).toBeVisible();
    await page.getByTestId("cvat-provision-cancel").click();
    await expect(page.getByTestId("cvat-provision")).not.toBeVisible();
    await expect(page.getByTestId("workforce-panel")).toBeVisible();
    await page.getByTestId("workforce-planning-tab").click();
    await expect(page.getByTestId("workforce-team-manager")).toBeVisible();
    await page.getByTestId("workforce-assignment-policy").locator("summary").click();
    await expect(page.getByTestId("workforce-assignment-policy")).toHaveAttribute("open", "");
    await page.setViewportSize({ width: 1024, height: 900 });
    await expect(page.getByTestId("workforce-team-save")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: "../../../.state/personnel-planning-1024.png", fullPage: true });
    await page.goBack();
    await expect(page.getByTestId("cvat-provision-open")).toBeVisible();
    expect(errors).toEqual([]);
  } finally {
    const deleted = await page.request.delete(root, { headers });
    expect(deleted.ok(), await deleted.text()).toBe(true);
  }
});
