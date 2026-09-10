import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  timeout: 60_000,
  workers: 1,
  use: { baseURL: process.env.CVAT_BROWSER_URL ?? "http://localhost:8086", trace: "retain-on-failure", screenshot: "only-on-failure" },
  outputDir: "../../../.state/playwright-results",
});
