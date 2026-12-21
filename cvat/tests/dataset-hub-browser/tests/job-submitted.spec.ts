import { test, expect } from '@playwright/test';

const token = process.env.CVAT_ADMIN_TOKEN;
if (!token) throw new Error('CVAT_ADMIN_TOKEN is required');

// An annotator opening a submitted job used to see an endless spinner.
for (const [stage, state, title] of [
    ['validation', 'new', 'Công việc #7 đang chờ duyệt'],
    ['acceptance', 'new', 'Công việc #7 đang chờ nghiệm thu'],
    ['acceptance', 'completed', 'Công việc #7 đã được nghiệm thu'],
]) {
    test(`a submitted job in ${stage}/${state} explains why it does not open`, async ({ browser }) => {
        const context = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${token}` } });
        const page = await context.newPage();
        await context.route('**/v1/cvat/jobs/7/objects', (route) => route.fulfill({
            status: 403,
            json: { detail: 'Annotators can prepare CVAT objects only while the job is in annotation: '
                + `job_id=7, stage=${stage}, state=${state}` },
        }));
        await page.goto('/tasks/1/jobs/7');
        await expect(page.locator('.cvat-job-submitted')).toContainText(title, { timeout: 30_000 });
        await expect(page.locator('.cvat-spinner')).toHaveCount(0);
        await expect(page.locator('.cvat-notification-notice-fetch-job-failed')).toHaveCount(0);
        await context.close();
    });
}
