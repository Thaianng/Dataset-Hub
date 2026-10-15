import { test, expect } from '@playwright/test';
import fs from 'node:fs';

const path = process.env.TRANSFER_FIXTURE;
if (!path) throw new Error('TRANSFER_FIXTURE must identify a disposable dataset with before/after-transfer versions');
const fixture = JSON.parse(fs.readFileSync(path, 'utf8'));

test('dataset detail and image labels remain consistent after splitting a job', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1600, height: 1000 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const response = await page.request.get(`/api/tasks/${fixture.task}/data/meta`);
    expect(response.ok()).toBe(true);
    const meta = await response.json();
    await page.goto(`/datasets/${fixture.dataset}?tab=viewer`);
    await page.getByTestId('viewer-mode-table').click();
    await expect(page.locator('[data-testid^="image-open-"]')).toHaveCount(4);
    for (const frame of [0, fixture.child_frame]) {
        const hash = meta.frames[frame].name.match(/[a-f0-9]{64}/)?.[0];
        expect(hash).toBeTruthy();
        await page.getByTestId(`image-open-${hash}`).click();
        await expect(page.getByTestId('infer-block-0')).toBeVisible();
        await expect(page.locator('[data-testid^="infer-block-"]').filter({has: page.locator('.infer-block-number')})).toHaveCount(1);
        await expect(page.locator('[data-testid^="image-edit-"]')).toHaveCount(1);
        await expect(page.getByTestId(`image-edit-${frame === 0 ? fixture.job : fixture.child}`)).toBeVisible();
        await page.getByTestId('infer-block-0').click();
        const expectedText = frame === 0 ? 'human edit' : `page-${frame}`;
        await expect(page.getByTestId('infer-block-0').locator('.infer-block-content')).toContainText(expectedText);
        for (const version of ['before-transfer', 'after-transfer']) {
            await page.getByTestId('image-view-version').selectOption(version);
            await expect(page.getByTestId('infer-block-0')).toBeVisible();
            await page.getByTestId('infer-block-0').click();
            await expect(page.getByTestId('infer-block-0').locator('.infer-block-content')).toContainText(expectedText);
            await expect(page.locator('[data-testid^="image-edit-"]')).toHaveCount(0);
        }
        await page.screenshot({path: `/tmp/dataset-transfer-image-${frame}.png`});
        await page.keyboard.press('Escape');
        await expect(page.getByTestId('viewer-version')).toBeVisible();
    }
    await page.getByTestId('viewer-version').selectOption('after-transfer');
    await expect(page.locator('[data-testid^="image-open-"]')).toHaveCount(4);
    expect(errors).toEqual([]);
    await context.close();
});
