import { test, expect } from '@playwright/test';
import fs from 'node:fs';

const fixturePath = process.env.WORKFORCE_CAPACITY_FIXTURE;
if (!fixturePath) throw new Error('WORKFORCE_CAPACITY_FIXTURE must point to temporary capacity-test accounts');
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));

test('admin manages per-person image quota in Accounts without losing the page on close', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1600, height: 1000 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto('/admin/users');
    await expect(page.getByTestId('annotator-capacity-panel')).toBeVisible();
    await page.getByTestId('capacity-search').fill(fixture.name);
    await page.getByTestId(`capacity-edit-${fixture.cvat_id}`).click();
    await expect(page.getByTestId('capacity-edit-modal').getByRole('dialog')).toBeVisible();
    await page.getByTestId('capacity-image-limit').fill('7');
    const saved = page.waitForResponse((response) => response.request().method() === 'PUT'
        && response.url().includes(`/annotators/${fixture.user_id}/capacity`));
    await page.getByTestId('capacity-image-save').click();
    expect((await saved).ok()).toBe(true);
    await expect(page.getByTestId('capacity-edit-modal').getByRole('dialog')).not.toBeVisible();
    await page.getByTestId(`capacity-edit-${fixture.cvat_id}`).click();
    await expect(page.getByTestId('capacity-image-limit')).toHaveValue('7');
    await page.getByTestId('capacity-image-limit').fill('0');
    const paused = page.waitForResponse((response) => response.request().method() === 'PUT'
        && response.url().includes(`/annotators/${fixture.user_id}/capacity`));
    await page.getByTestId('capacity-image-save').click();
    expect((await paused).ok()).toBe(true);
    await expect(page.getByTestId('capacity-edit-modal').getByRole('dialog')).not.toBeVisible();
    await page.getByTestId('capacity-settings-open').click();
    await expect(page.getByTestId('capacity-global-jobs')).toBeVisible();
    await page.getByTestId('capacity-global-jobs').press('Escape');
    await expect(page.getByTestId('capacity-settings-modal').getByRole('dialog')).not.toBeVisible();
    await expect(page.getByTestId('AdminUsersPage')).toBeVisible();
    await page.getByTestId('capacity-search').fill('');
    await page.getByTestId('annotator-capacity-panel').screenshot({ path: '/tmp/workforce-capacity.png' });
    await page.setViewportSize({ width: 1100, height: 950 });
    await expect(page.getByTestId('annotator-capacity-table')).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2)).toBe(false);
    const clippedProgress = await page.locator('.capacity-progress-item').evaluateAll((items) =>
        items.some((item) => item.scrollWidth > item.clientWidth + 1));
    expect(clippedProgress).toBe(false);
    expect(errors).toEqual([]);
    await context.close();
});
