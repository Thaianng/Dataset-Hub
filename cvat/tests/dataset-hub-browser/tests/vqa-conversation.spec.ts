import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import type { ImageLabels } from '../../../cvat-ui/src/components/dataset-hub/api/types';
import { isRecord } from '../../../cvat-ui/src/components/dataset-hub/pages/workspace/labelObjects';

test('stored VQA conversations open, retain every turn, refresh and navigate without crashing', async ({ browser }) => {
    test.setTimeout(120_000);
    const fixturePath = process.env.VQA_FIXTURE;
    if (!fixturePath) throw new Error('VQA_FIXTURE must point to a temporary read-only test account');
    const fixture: { admin_token: string; cases: { dataset: string; hash: string; slug: string; labels: ImageLabels[] }[] } = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
    if (typeof fixture.admin_token !== 'string' || !Array.isArray(fixture.cases) || !fixture.cases.length
        || fixture.cases.some(item => typeof item.dataset !== 'string' || typeof item.hash !== 'string' || typeof item.slug !== 'string' || !Array.isArray(item.labels))) {
        throw new Error('VQA_FIXTURE requires an admin token and dataset/hash/slug/labels cases');
    }
    const baseURL = process.env.CVAT_BROWSER_URL;
    if (!baseURL) throw new Error('CVAT_BROWSER_URL is required for application-scoped authentication');
    const origin = new URL(baseURL).origin;
    const context = await browser.newContext({ viewport: { width: 1500, height: 1000 } });
    await context.route(url => url.origin === origin, async route => {
        await route.continue({ headers: { ...route.request().headers(), Authorization: `Token ${fixture.admin_token}` } });
    });
    const page = await context.newPage();
    page.setDefaultTimeout(20_000);
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    for (const item of fixture.cases) {
        await page.goto(`/datasets/${item.dataset}?tab=viewer`);
        await page.getByTestId('viewer-mode-table').click();
        await page.getByTestId(`image-open-${item.hash}`).click();
        await expect(page.getByTestId('image-label-canvas')).toBeVisible();
        await expect(page.getByTestId('image-label-canvas').getByRole('alert')).toHaveCount(0);
        await expect(page.getByTestId('image-label-error')).toHaveCount(0);
        await page.getByTestId('infer-block-0').click();
        for (const entry of item.labels) {
            if (!isRecord(entry.label)) throw new Error('Stored VQA label must be an object');
            const turns = entry.label.conversations;
            if (!Array.isArray(turns) || !turns.length) throw new Error('Real VQA fixture needs a stored conversation');
            for (const turn of turns) {
                if (!isRecord(turn) || typeof turn.content !== 'string') throw new Error('Conversation content must be a string');
                await expect(page.getByTestId('infer-block-0').locator('.infer-block-content')).toContainText(turn.content);
            }
        }
        const refreshed = page.waitForResponse(response => response.url().endsWith(`/workspace/images/${item.hash}`) && response.request().method() === 'POST');
        await page.getByTestId('image-refresh').click();
        expect((await refreshed).ok()).toBe(true);
        await expect(page.getByTestId('infer-block-0').locator('.infer-block-content')).toBeVisible();
        await expect(page.getByTestId('image-label-error')).toHaveCount(0);
        await page.getByTestId('image-next').click();
        await expect(page.getByTestId('infer-block-0')).toBeVisible();
        await page.getByTestId('infer-block-0').click();
        await expect(page.getByTestId('infer-block-0').locator('.infer-block-content')).toBeVisible();
        await expect(page.getByTestId('image-label-error')).toHaveCount(0);
        expect(await page.getByTestId('image-label-canvas').locator('img').evaluate(async element => {
            const source = element.getAttribute('src');
            if (!source) throw new Error('Image inspector requires an image URL');
            const image = new Image();
            image.src = source;
            await image.decode();
            return image.naturalWidth > 0 && image.naturalHeight > 0;
        })).toBe(true);
        await expect(page.getByTestId('image-label-canvas').getByRole('alert')).toHaveCount(0);
        await page.screenshot({ path: `/tmp/${item.slug.split('/').at(-1)}-fixed.png` });
    }
    expect(errors).toEqual([]);
    await context.close();
});
