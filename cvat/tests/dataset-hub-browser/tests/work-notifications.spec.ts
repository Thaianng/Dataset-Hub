import { readFileSync } from 'node:fs';
import { test, expect } from '@playwright/test';

test('personal inbox fits narrow screens and keeps read state when filtering', async ({ browser }) => {
    const path = process.env.CVAT_ISSUE_REVIEW_FIXTURE;
    test.skip(!path, 'Uses real isolated partner accounts and native CVAT jobs');
    test.setTimeout(90_000);
    const fixture: { tokens: { reviewer: string; annotator: string }; task: number; job: number } = JSON.parse(readFileSync(path!, 'utf8'));
    const context = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${fixture.tokens.reviewer}` } });
    const page = await context.newPage();
    page.setDefaultTimeout(10_000);
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    try {
        const reported = await context.request.post('/api/issues', {
            headers: { Authorization: `Token ${fixture.tokens.annotator}` },
            data: { job: fixture.job, frame: 0, position: [1, 1, 10, 10], message: 'Cần hỗ trợ kiểm tra bảng' },
        });
        expect(reported.status(), await reported.text()).toBe(201);
        await page.goto(`/tasks/${fixture.task}/jobs/${fixture.job}`);
        await expect(page.locator('#cvat_canvas_content')).toBeVisible({ timeout: 30_000 });
        for (const width of [390, 768, 1440]) {
            await page.setViewportSize({ width, height: 900 });
            await page.getByTestId('hub-notifications-bell').click();
            const panel = page.getByTestId('hub-notifications-panel');
            await expect(panel.locator('[data-testid^="work-notification-"]').first()).toBeVisible();
            const bounds = await panel.boundingBox();
            expect(bounds).not.toBeNull();
            expect(bounds!.x).toBeGreaterThanOrEqual(0);
            expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
            await page.screenshot({ path: `../../../.state/notifications-browser/inbox-${width}.png`, animations: 'disabled' });
            await page.getByTestId('hub-notifications-bell').click();
        }
        await page.getByTestId('hub-notifications-bell').click();
        await page.getByTestId('work-notifications-read-all').click();
        await expect(page.getByTestId('work-notifications-read-all')).toBeDisabled();
        const filters = page.getByTestId('work-notifications-filter').locator('label');
        await expect(filters).toHaveCount(2);
        await filters.nth(1).click();
        await expect(page.getByTestId('hub-notifications-panel').locator('[data-testid^="work-notification-"]')).toHaveCount(0);
        await page.reload();
        await page.getByTestId('hub-notifications-bell').click();
        await expect(page.getByTestId('work-notifications-read-all')).toBeDisabled();
        const inbox = await page.request.get('/api/dataset-hub/v1/work-notifications?unread=true');
        expect(inbox.ok()).toBe(true);
        expect(await inbox.json()).toMatchObject({ total: 0, unread: 0, items: [] });
        expect(errors).toEqual([]);
    } finally {
        await context.close();
    }
});
