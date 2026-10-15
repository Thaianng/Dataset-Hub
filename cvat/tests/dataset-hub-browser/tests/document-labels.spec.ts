import { test, expect } from '@playwright/test';
import fs from 'node:fs';
const path = process.env.DOCUMENT_FIXTURE;
if (!path) throw new Error('DOCUMENT_FIXTURE must identify a disposable job seeded with KIE and QA');
const fixture = JSON.parse(fs.readFileSync(path, 'utf8'));

test('annotator edits bbox-free fields beside the image and saves through the native job', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1600, height: 1000 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.annotator_token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto(`/tasks/${fixture.task}/jobs/${fixture.job}`);
    await page.getByTestId('document-label-tab').click();
    await expect(page.locator('[data-testid^="document-card-"]')).toHaveCount(2);
    const first = page.locator('[data-testid^="document-card-"]').first();
    await first.getByTestId('document-edit').click();
    await first.getByTestId('document-value').fill('002');
    await first.getByTestId('document-apply').click();
    await page.getByTestId('document-add').click();
    await page.getByTestId('document-key').fill('seller');
    await page.getByTestId('document-value').fill('Công ty ABC');
    await page.getByTestId('document-apply').click();
    await expect(page.locator('[data-testid^="document-card-"]')).toHaveCount(3);
    await page.getByTestId('document-mode-qa').click();
    await expect(page.locator('[data-testid^="document-card-"]')).toHaveCount(1);
    await page.getByTestId('document-edit').click();
    await page.getByTestId('document-value').fill('Nguyễn Bình');
    await page.getByTestId('document-apply').click();
    await page.getByTestId('document-add').click();
    await page.getByTestId('document-key').fill('Temporary question');
    await page.getByTestId('document-value').fill('Temporary answer');
    await page.getByTestId('document-apply').click();
    await expect(page.locator('[data-testid^="document-card-"]')).toHaveCount(2);
    await page.locator('[data-testid^="document-card-"]').last().getByTestId('document-delete').click();
    await page.locator('#document-delete-confirm').click();
    await expect(page.locator('[data-testid^="document-card-"]')).toHaveCount(1);
    const saved = page.waitForResponse((response) => response.url().includes(`/jobs/${fixture.job}/annotations`) &&
        ['PATCH', 'PUT'].includes(response.request().method()));
    await page.locator('.cvat-annotation-header-save-button').click();
    expect((await saved).ok()).toBe(true);
    await expect.poll(async () => {
        const response = await page.request.get(`/api/jobs/${fixture.job}/annotations`);
        return (await response.json()).tags.length;
    }).toBe(4);
    await page.reload();
    await page.getByTestId('document-label-tab').click();
    await expect(page.locator('[data-testid^="document-card-"]')).toHaveCount(3);
    await expect(page.getByTestId('document-label-editor')).toContainText('Công ty ABC');
    await page.screenshot({ path: '/tmp/document-editor.png' });
    expect(errors).toEqual([]);
    await context.close();
});

test('Hub displays current and frozen KIE/QA; native history can load and restore tags', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1600, height: 1000 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const meta = await (await page.request.get(`/api/tasks/${fixture.task}/data/meta`)).json();
    const hash = meta.frames[0].name.match(/[a-f0-9]{64}/)[0];
    await page.goto(`/datasets/${fixture.dataset}?tab=viewer`);
    await page.getByTestId('viewer-mode-table').click();
    await page.getByTestId(`image-open-${hash}`).click();
    await expect(page.locator('[data-testid^="infer-block-"]').filter({has: page.locator('.infer-block-number')})).toHaveCount(4);
    await page.getByTestId('image-view-version').selectOption('document-before');
    await expect(page.locator('[data-testid^="infer-block-"]').filter({has: page.locator('.infer-block-number')})).toHaveCount(4);
    await page.getByTestId('infer-block-0').click();
    await expect(page.getByTestId('infer-block-0').locator('.infer-block-content')).toBeVisible();
    await page.keyboard.press('Escape');
    await page.goto(`/tasks/${fixture.task}/jobs/${fixture.job}`);
    await page.getByTestId('document-label-tab').click();
    await page.getByTestId('cvat-image-history-open').click();
    await page.locator('[data-testid^="cvat-history-revision-"]').first().click();
    await expect(page.getByTestId('cvat-history-loading')).not.toBeVisible();
    await expect(page.locator('[data-testid^="document-card-"]')).toHaveCount(3);
    await page.getByTestId('cvat-image-history-open').click();
    await page.getByTestId('cvat-history-current').click();
    await expect(page.getByTestId('cvat-history-loading')).not.toBeVisible();
    await expect(page.locator('[data-testid^="document-card-"]')).toHaveCount(3);
    expect(errors).toEqual([]);
    await context.close();
});
