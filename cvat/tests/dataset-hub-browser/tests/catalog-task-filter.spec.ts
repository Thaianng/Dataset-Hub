import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test, expect, type APIResponse } from "@playwright/test";

test("catalog task filters are visible and combine correctly for datasets with multiple tasks", async ({ page }) => {
  const authFile = process.env.CVAT_CATALOG_AUTH;
  test.skip(!authFile, "Requires a disposable account on a live Dataset Hub");
  test.setTimeout(120_000);
  const auth: { base_url: string; token: string } = JSON.parse(readFileSync(authFile!, "utf8"));
  if (typeof auth.base_url !== "string" || !auth.base_url || typeof auth.token !== "string" || !auth.token) {
    throw new Error("CVAT_CATALOG_AUTH requires base_url and token");
  }
  const origin = new URL(auth.base_url).origin;
  const headers = { Authorization: `Token ${auth.token}` };
  await page.context().route(`${origin}/**`, (route) => route.continue({
    headers: { ...route.request().headers(), ...headers },
  }));
  const hub = `${origin}/api/dataset-hub/v1`;
  const prefix = `Catalog task ${randomUUID()}`;
  const fixtures = [
    { id: randomUUID(), task: ["key-information-extraction"] },
    { id: randomUUID(), task: ["object-detection"] },
    { id: randomUUID(), task: ["key-information-extraction", "object-detection"] },
    { id: randomUUID(), task: ["text-recognition", "image-text-to-text"] },
    { id: randomUUID(), task: ["visual-question-answering"] },
    { id: randomUUID(), task: ["image-classification"] },
  ];
  const created: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  async function checked(response: APIResponse, status: number): Promise<void> {
    expect(response.status(), await response.text()).toBe(status);
  }
  async function checkCards(ids: string[]): Promise<void> {
    await expect.poll(async () => page.locator('[data-testid^="dataset-card-"]').evaluateAll((cards) => cards
      .map((card) => card.getAttribute("data-testid")!.slice("dataset-card-".length)).sort())).toEqual([...ids].sort());
  }
  try {
    for (const fixture of fixtures) {
      await checked(await page.request.post(`${hub}/datasets`, { headers, data: {
        dataset_id: fixture.id, slug: `catalog-task-${fixture.id}`, pretty_name: `${prefix} ${fixture.task.join(" + ")}`,
        task_categories: fixture.task,
      } }), 201);
      created.push(fixture.id);
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`${origin}/datasets`);
    await page.getByTestId("catalog-search").fill(prefix);
    await checkCards(created);
    await expect(page.getByTestId("filter-group-tasks")).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByTestId("filter-tasks-key-information-extraction")).toBeInViewport();
    await expect(page.getByTestId("filter-tasks-object-detection")).toBeVisible();

    for (const viewport of [{ width: 1440, height: 768 }, { width: 1024, height: 600 }]) {
      await page.setViewportSize(viewport);
      await page.getByTestId("filter-expand-tasks").click();
      const sidebar = page.getByRole("complementary", { name: "Bộ lọc dataset" });
      const bounds = await sidebar.boundingBox();
      if (!bounds) throw new Error("Catalog filter sidebar has no visible bounds");
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(viewport.height);
      await sidebar.hover();
      await page.mouse.wheel(0, 10_000);
      await expect.poll(() => sidebar.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
      await expect(page.getByTestId("filter-group-license")).toBeInViewport();
      await page.getByTestId("filter-collapse-tasks").click();
    }
    await page.setViewportSize({ width: 1440, height: 1000 });

    await page.getByTestId("filter-tasks-key-information-extraction").click();
    await checkCards([fixtures[0].id, fixtures[2].id]);
    await page.getByTestId("filter-tasks-object-detection").click();
    await checkCards([fixtures[0].id, fixtures[1].id, fixtures[2].id]);
    await page.getByTestId("filter-tasks-key-information-extraction").click();
    await checkCards([fixtures[1].id, fixtures[2].id]);
    await page.getByTestId("catalog-view-table").click();
    await expect(page.getByTestId(`dataset-open-${fixtures[1].id}`)).toBeVisible();
    await expect(page.getByTestId(`dataset-open-${fixtures[0].id}`)).toHaveCount(0);
    await page.getByTestId("catalog-view-cards").click();
    await checkCards([fixtures[1].id, fixtures[2].id]);
    await page.getByTestId("filter-clear").click();
    await checkCards(created);

    await page.getByTestId("filter-search-tasks").fill("text-recognition");
    await page.getByTestId("filter-tasks-text-recognition").click();
    await checkCards([fixtures[3].id]);
    await page.getByTestId("filter-clear").click();
    await page.getByTestId("filter-search-tasks").fill("Visual Question");
    await page.getByTestId("filter-tasks-visual-question-answering").click();
    await checkCards([fixtures[4].id]);
    await page.getByTestId("filter-clear").click();
    await page.getByTestId("filter-search-tasks").fill("");
    await checkCards(created);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByTestId("filter-toggle").click();
    await page.getByTestId("filter-group-tasks").click();
    const mobileSidebar = page.getByRole("complementary", { name: "Bộ lọc dataset" });
    expect(await mobileSidebar.evaluate((element) => getComputedStyle(element).overflowY)).toBe("visible");
    await page.getByTestId("filter-tasks-key-information-extraction").click();
    await checkCards([fixtures[0].id, fixtures[2].id]);
    expect(errors).toEqual([]);
  } finally {
    for (const id of created) await checked(await page.request.delete(`${hub}/datasets/${id}`, { headers }), 204);
  }
});
