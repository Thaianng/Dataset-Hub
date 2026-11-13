import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

test("guide and roadmap are accessible from the Dataset Hub header", async ({ context, page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));

  const sessionFile = process.env.CVAT_ADMIN_SESSION_FILE;
  if (sessionFile) {
    const baseURL = process.env.CVAT_BROWSER_URL;
    if (!baseURL) throw new Error("CVAT_BROWSER_URL is required with CVAT_ADMIN_SESSION_FILE");
    const url = new URL(baseURL);
    await context.addCookies([{ name: "sessionid", value: readFileSync(sessionFile, "utf8").trim(), domain: url.hostname, path: "/", secure: url.protocol === "https:" }]);
    await page.goto("/datasets");
  } else {
    const credentials: { username: string; password: string } = JSON.parse(
      readFileSync(new URL("../../../../.state/cvat-bootstrap.json", import.meta.url), "utf8"),
    );
    await page.goto("/auth/login?next=/datasets");
    await page.locator("#credential").fill(credentials.username);
    await page.locator("#password").fill(credentials.password);
    await page.locator('button[type="submit"]').click();
  }
  await expect(page.getByTestId("hub-datasets")).toHaveAttribute("aria-current", "page");
  await page.getByTestId("hub-guide").click();

  await expect(page).toHaveURL(/\/docs\/guide$/);
  await expect(page.getByTestId("hub-guide")).toHaveAttribute("aria-current", "page");
  await expect(page.getByTestId("hub-datasets")).not.toHaveAttribute("aria-current", "page");
  await expect(page.getByTestId("guide-tab")).toHaveAttribute("aria-selected", "true");
  await page.getByTestId("guide-glossary-link").click();
  await expect(page).toHaveURL(/#glossary$/);
  await expect(page.getByTestId("guide-glossary")).toHaveAttribute("open", "");
  await expect(page.getByTestId("guide-glossary").getByRole("table")).toBeVisible();
  await page.getByTestId("link-guide-schema").click();
  await expect(page.getByTestId("guide-schema")).toHaveAttribute("open", "");
  await page.getByTestId("guide-troubleshooting-link").click();
  await expect(page).toHaveURL(/#troubleshooting$/);
  await expect(page.getByTestId("guide-troubleshooting")).toBeInViewport();
  await page.getByTestId("guide-error-duplicates").locator("summary").click();
  await expect(page.getByTestId("guide-error-duplicates")).toHaveAttribute("open", "");
  await page.getByTestId("guide-visual-walkthrough").locator("summary").click();
  await expect(page.locator(".guide-step-card")).toHaveCount(6);
  await expect(page.locator(".guide-screenshot-grid img")).toHaveCount(7);
  await expect(page.locator(".guide-deep-dive")).toHaveCount(4);
  await expect(page.locator(".guide-deep-screenshots img")).toHaveCount(7);
  await expect(page.locator(".guide-job-states > div")).toHaveCount(8);
  await page.getByTestId("guide-review-controls").click();
  await expect(page.getByRole("dialog").locator(".guide-preview-legend li")).toHaveCount(4);
  await page.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await page.getByTestId("guide-screenshot-1-1").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await page.getByTestId("guide-deep-screenshot-3-1").click();
  await expect(page.getByRole("dialog").locator(".guide-preview-legend li")).toHaveCount(3);
  await page.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await page.screenshot({ path: "../../../.state/guide-how-to-use.png", fullPage: true, animations: "disabled" });

  await page.getByTestId("roadmap-tab").click();
  await expect(page.getByTestId("roadmap-tab")).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".roadmap-column")).toHaveCount(3);
  await page.screenshot({ path: "../../../.state/guide-roadmap.png", fullPage: true, animations: "disabled" });
  await page.getByTestId("hub-trash").click();
  await expect(page.getByTestId("hub-trash")).toHaveAttribute("aria-current", "page");
  await page.getByTestId("hub-accounts").click();
  await expect(page.getByTestId("hub-accounts")).toHaveAttribute("aria-current", "page");
  await page.getByTestId("hub-datasets").click();
  await expect(page.getByTestId("hub-datasets")).toHaveAttribute("aria-current", "page");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/docs/guide#guide-cvat");
  await expect(page.getByTestId("guide-cvat")).toHaveAttribute("open", "");
  const sectionBounds = await page.getByTestId("guide-cvat").boundingBox();
  expect(sectionBounds).not.toBeNull();
  if (!sectionBounds) throw new Error("CVAT guide section has no layout bounds");
  expect(sectionBounds.width).toBeLessThanOrEqual(390);
  await page.goto("/docs/guide#glossary");
  const glossary = page.getByTestId("guide-glossary");
  await expect(glossary).toHaveAttribute("open", "");
  expect(await glossary.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
  expect(pageErrors).toEqual([]);
});
