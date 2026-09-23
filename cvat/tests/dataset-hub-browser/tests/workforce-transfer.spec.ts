import { test, expect } from '@playwright/test';
import fs from 'node:fs';

const path = process.env.TRANSFER_FIXTURE;
if (!path) throw new Error('TRANSFER_FIXTURE must identify a disposable split image task');
const fixture = JSON.parse(fs.readFileSync(path, 'utf8'));

test('partitioned native jobs render and Hub transfers remaining untouched images', async ({ browser }) => {
    const errors: string[] = [];
    const admin = await browser.newContext({ viewport: { width: 1600, height: 1000 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    for (const [job, frame, token] of [[fixture.job, 0, fixture.annotator_token],
        [fixture.child, fixture.child_frame, fixture.second_token]]) {
        const worker = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${token}` } });
        const view = await worker.newPage();
        view.on('pageerror', (error) => errors.push(error.message));
        await view.goto(`/tasks/${fixture.task}/jobs/${job}?frame=${frame}`);
        await expect(view.locator('#cvat_canvas_content')).toBeVisible({ timeout: 30000 });
        await expect(view.getByTestId('cvat-frame-confirm')).toBeVisible();
        await view.screenshot({ path: `/tmp/transfer-cvat-${job}.png` });
        await worker.close();
    }
    const page = await admin.newPage();
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto(`/datasets/${fixture.dataset}?tab=members`);
    await page.getByTestId(`workforce-transfer-${fixture.job}`).click();
    await expect(page.getByTestId('untouched-transfer-count')).toHaveText('1');
    await expect(page.getByTestId('untouched-transfer-confirm')).toBeDisabled();
    await page.setViewportSize({ width: 1100, height: 950 });
    await page.screenshot({ path: '/tmp/transfer-hub-preview.png' });
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2)).toBe(false);
    const target = page.getByTestId('untouched-transfer-person').locator('input');
    await target.focus();
    await target.press('ArrowDown');
    await target.press('Enter');
    await expect(page.getByTestId('untouched-transfer-confirm')).toBeEnabled();
    const transferred = page.waitForResponse((response) => response.request().method() === 'POST'
        && response.url().endsWith(`/jobs/${fixture.job}/transfer`));
    await page.getByTestId('untouched-transfer-confirm').click();
    const response = await transferred;
    expect(response.status(), await response.text()).toBe(200);
    const result = await response.json();
    expect(result.images).toBe(1);
    await expect(page.getByTestId('untouched-transfer-panel')).toHaveCount(0);
    await expect(page.getByTestId('workforce-panel')).toBeVisible();
    await page.getByTestId(`workforce-transfer-${fixture.job}`).click();
    await expect(page.getByTestId('untouched-transfer-count')).toHaveText('0');
    await expect(page.getByTestId('untouched-transfer-confirm')).toBeDisabled();
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('workforce-panel')).toBeVisible();
    expect(errors).toEqual([]);
    await admin.close();
});
