import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import type { ModelVersionCatalog } from '../../../cvat-ui/src/components/dataset-hub/api/training-model-versions';

const authPath = process.env.TRAINING_MODEL_VERSIONS_AUTH;
if (!authPath) throw new Error('TRAINING_MODEL_VERSIONS_AUTH must point to administrator request headers');
const auth: { headers: Record<string, string> } = JSON.parse(fs.readFileSync(authPath, 'utf8'));

test('DLA/KIE registry renders real snapshots, comparisons and dataset details without a Coder connection', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1100 }, extraHTTPHeaders: auth.headers });
    const page = await context.newPage();
    const errors: string[] = [];
    const workspaceRequests: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (request) => {
        if (/\/training\/(gpus|connection|runs|plans|scripts)(\?|$)/.test(request.url())) workspaceRequests.push(request.url());
    });
    const loaded = page.waitForResponse((response) => response.url().endsWith('/v1/training/model-versions'));
    await page.goto('/training?tab=versions');
    const response = await loaded;
    expect(response.status()).toBe(200);
    const catalog: ModelVersionCatalog = await response.json();
    const cards = page.locator('[data-testid^="model-version-"]');
    const dla = catalog.versions.filter((version) => version.task === 'dla');
    const kie = catalog.versions.filter((version) => version.task === 'kie');
    expect(dla.length).toBeGreaterThan(0);
    expect(kie.length).toBeGreaterThan(0);
    await expect(cards).toHaveCount(dla.length);
    const card = page.getByTestId(`model-version-${dla[0].version_id}`);
    await page.getByTestId(`model-toggle-${dla[0].version_id}`).click();
    await expect(card.locator('.model-body')).toBeHidden();
    await page.getByTestId(`model-toggle-${dla[0].version_id}`).click();
    await expect(card.locator('.model-body')).toBeVisible();
    await page.getByTestId(`model-datasets-${dla[0].version_id}`).click();
    await expect(card.locator('.dataset-bars > div')).toHaveCount(Object.keys(dla[0].data.train.datasets ?? {}).length);
    await page.screenshot({ path: '../../../.state/idp-model-versions/dla-desktop.png', fullPage: false });

    await page.getByTestId('model-task-kie').click();
    await expect(cards).toHaveCount(kie.length);
    const version = kie[0].version_id;
    const mine = catalog.kie_bench.runs.find((run) => run.version_id === version);
    expect(mine).toBeDefined();
    if (!mine) throw new Error(`KIE benchmark missing for ${version}`);
    const other = catalog.kie_bench.runs.find((run) => run.run !== mine.run && !run.baseline);
    expect(other).toBeDefined();
    if (!other) throw new Error('A second KIE benchmark model is required for comparison');
    await page.getByTestId(`kie-compare-${version}`).selectOption(other.run);
    for (const suite of Object.keys(mine.suites)) {
        const direct = catalog.kie_bench.deltas[`${mine.run}|${other.run}`]?.[suite];
        const reverse = catalog.kie_bench.deltas[`${other.run}|${mine.run}`]?.[suite];
        if (!direct && !reverse) throw new Error(`KIE comparison lacks CI data: ${mine.run}, ${other.run}, ${suite}`);
        const delta = direct ?? { delta: -reverse.delta, ci95: [-reverse.ci95[1], -reverse.ci95[0]] };
        const number = (value: number): string => value.toLocaleString('vi-VN', {
            minimumFractionDigits: 2, maximumFractionDigits: 2,
        });
        await expect(page.getByTestId(`kie-delta-${version}-${suite}`)).toHaveText(
            `${delta.delta > 0 ? '+' : ''}${number(delta.delta)} [${number(delta.ci95[0])}; ${number(delta.ci95[1])}]`,
        );
    }
    await page.getByTestId(`kie-datasets-${version}`).click();
    await expect(page.getByTestId(`kie-dataset-table-${version}`).locator('tbody tr')).toHaveCount(Object.keys(mine.datasets).length);
    await page.screenshot({ path: '../../../.state/idp-model-versions/kie-desktop.png', fullPage: false });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: '../../../.state/idp-model-versions/kie-mobile.png', fullPage: false });
    const refreshed = page.waitForResponse((result) => result.url().endsWith('/v1/training/model-versions'));
    await page.getByTestId('model-versions-refresh').click();
    expect((await refreshed).status()).toBe(200);
    expect(workspaceRequests).toEqual([]);
    expect(errors).toEqual([]);
    await context.close();
});
