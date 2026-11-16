import { readFileSync } from 'node:fs';
import { test, expect } from '@playwright/test';

test('personal inbox fits narrow screens and keeps read state when filtering', async ({ browser }) => {
    const path = process.env.CVAT_ISSUE_REVIEW_FIXTURE;
    test.skip(!path, 'Uses real isolated partner accounts and native CVAT jobs');
    test.setTimeout(90_000);
    const fixture: { tokens: { reviewer: string; annotator: string; admin: string }; task: number; job: number } = JSON.parse(readFileSync(path!, 'utf8'));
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
            await expect(page.locator('.hub-review-popover')).toHaveCSS('opacity', '1');
            await expect(page.locator('.hub-review-popover .ant-popover-inner')).not.toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
            const bounds = await panel.boundingBox();
            expect(bounds).not.toBeNull();
            expect(bounds!.x).toBeGreaterThanOrEqual(0);
            expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
            await page.screenshot({ path: `../../../.state/notifications-browser/inbox-${width}.png`, animations: 'disabled' });
            await panel.screenshot({ path: `../../../.state/notifications-browser/panel-${width}.png`, animations: 'disabled' });
            await page.getByTestId('hub-notifications-close').click();
            await expect(panel).not.toBeVisible();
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
        const adminContext = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${fixture.tokens.admin}` } });
        try {
            const admin = await adminContext.newPage();
            admin.on('pageerror', (error) => errors.push(error.message));
            await admin.goto(`/tasks/${fixture.task}/jobs/${fixture.job}`);
            await expect(admin.locator('#cvat_canvas_content')).toBeVisible({ timeout: 30_000 });
            const response = await admin.request.get('/api/dataset-hub/v1/admin/version-reviews?offset=0&limit=20');
            expect(response.ok()).toBe(true);
            const versions: { items: { dataset_id: string; dataset_version: string }[] } = await response.json();
            await admin.getByTestId('hub-notifications-bell').click();
            await admin.getByTestId('hub-notifications-versions-tab').click();
            if (versions.items.length) {
                const first = versions.items[0];
                await expect(admin.getByTestId(`hub-notification-${first.dataset_id}-${first.dataset_version}`)).toBeVisible();
            } else {
                await expect(admin.getByTestId('hub-notifications-panel').locator('.ant-tabs-tabpane-active .ant-empty')).toBeVisible();
            }
            await admin.screenshot({ path: '../../../.state/notifications-browser/admin-inbox-polish.png', animations: 'disabled' });
            await admin.getByTestId('hub-notifications-close').click();
            await expect(admin.getByTestId('hub-notifications-panel')).not.toBeVisible();
        } finally {
            await adminContext.close();
        }
        expect(errors).toEqual([]);
    } finally {
        await context.close();
    }
});
