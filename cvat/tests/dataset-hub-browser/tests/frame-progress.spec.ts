import { test, expect } from '@playwright/test';
import fs from 'node:fs';

const fixturePath = process.env.FRAME_PROGRESS_FIXTURE;
if (!fixturePath) throw new Error('FRAME_PROGRESS_FIXTURE must identify a disposable two-image job');
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));

test('annotator confirms an unchanged image and admin sees durable progress in Accounts', async ({ browser }) => {
    const worker = await browser.newContext({ viewport: { width: 1600, height: 1000 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.annotator_token}` } });
    const admin = await browser.newContext({ viewport: { width: 1600, height: 1000 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await worker.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto(`/tasks/${fixture.task}/jobs/${fixture.job}?frame=0`);
    await expect(page.locator('#cvat_canvas_content')).toBeVisible();
    const confirm = page.getByTestId('cvat-frame-confirm');
    await expect(confirm).toBeEnabled();
    const saved = page.waitForResponse((response) => response.request().method() === 'POST'
        && response.url().endsWith(`/jobs/${fixture.job}/frames/0/progress`));
    await confirm.click();
    expect((await saved).status()).toBe(200);
    await expect(confirm).toBeDisabled();
    await expect(confirm).toHaveText('Đã kiểm tra');
    await page.reload();
    await expect(confirm).toHaveText('Đã kiểm tra');
    await expect(confirm).toBeDisabled();
    await page.screenshot({ path: '/tmp/frame-progress-cvat.png' });
    await page.goto(`/tasks/${fixture.task}/jobs/${fixture.job}?frame=1`);
    await expect(confirm).toBeEnabled();
    const managerPage = await admin.newPage();
    managerPage.on('pageerror', (error) => errors.push(error.message));
    await managerPage.goto('/admin/users');
    await managerPage.getByTestId('capacity-search').fill(fixture.name);
    const progress = managerPage.getByTestId(`capacity-progress-${fixture.annotator_id}`);
    await expect(progress).toContainText(/Đã sửa\s*0/);
    await expect(progress).toContainText(/Đã kiểm tra\s*1/);
    await expect(progress).toContainText(/Chưa thao tác\s*1/);
    await managerPage.getByTestId('annotator-capacity-panel').screenshot({ path: '/tmp/frame-progress-accounts.png' });
    await managerPage.setViewportSize({ width: 1100, height: 950 });
    expect(await managerPage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2)).toBe(false);
    expect(errors).toEqual([]);
    await worker.close();
    await admin.close();
});
