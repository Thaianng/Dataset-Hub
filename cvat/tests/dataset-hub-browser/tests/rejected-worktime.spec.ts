import { readFileSync } from 'node:fs';
import { test, expect } from '@playwright/test';

test('rejected navigation preserves review panel and native events feed scoped productivity logs', async ({ browser }) => {
    const path = process.env.CVAT_REJECTED_WORKTIME_FIXTURE;
    test.skip(!path, 'Uses isolated native CVAT accounts, real images and ClickHouse');
    test.setTimeout(120_000);
    const fixture: {
        tokens: { reviewer: string; annotator: string }; task: number; job: number;
        engagement: number; reviewer: number; annotator: number;
    } = JSON.parse(readFileSync(path!, 'utf8'));
    const annotatorContext = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${fixture.tokens.annotator}` } });
    const reviewerContext = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${fixture.tokens.reviewer}` } });
    const page = await annotatorContext.newPage();
    const reviewer = await reviewerContext.newPage();
    const errors: string[] = [];
    for (const target of [page, reviewer]) target.on('pageerror', (error) => errors.push(error.message));
    const events: { job_id?: number; payload: string }[] = [];
    page.on('request', (request) => {
        if (new URL(request.url()).pathname === '/api/events' && request.method() === 'POST') {
            events.push(...request.postDataJSON().events);
        }
    });
    try {
        await page.goto(`/tasks/${fixture.task}/jobs/${fixture.job}?frame=1`);
        await expect(page.locator('#cvat_canvas_content')).toBeVisible({ timeout: 30_000 });
        await page.getByTestId('cvat-review-menu').click();
        await expect(page.getByTestId('frame-rejected-next')).toBeEnabled();
        await expect(page.getByTestId('frame-rejected-previous')).toBeEnabled();
        await page.getByTestId('frame-rejected-next').click();
        await expect(page.locator('.cvat-player-frame-selector input')).toHaveValue('2');
        await expect(page.getByTestId('frame-rejected-next')).toBeDisabled();
        await page.getByTestId('frame-rejected-previous').click();
        await expect(page.locator('.cvat-player-frame-selector input')).toHaveValue('0');
        await expect(page.getByTestId('frame-rejected-previous')).toBeDisabled();
        await expect(page.getByTestId('frame-rejected-next')).toBeEnabled();
        await page.getByTestId('frame-rejected-select').click();
        await page.getByTestId('frame-rejected-option-2').click();
        await expect(page.locator('.cvat-player-frame-selector input')).toHaveValue('2');
        await expect(page.getByTestId('cvat-frame-review')).toBeVisible();
        await expect(page.getByTestId('frame-rejected-previous')).toBeEnabled();
        await expect(page.getByTestId('frame-review-accept')).toHaveCount(0);
        await page.screenshot({ path: '../../../.state/rejected-worktime-browser/navigation.png', animations: 'disabled' });

        await reviewer.goto('/partner');
        await expect(reviewer.getByTestId('partner-portal')).toBeVisible({ timeout: 30_000 });
        await page.bringToFront();
        await expect.poll(() => page.evaluate(() => document.hasFocus())).toBe(true);
        const sent = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/events' &&
            response.request().method() === 'POST');
        await page.keyboard.press('ControlOrMeta+s');
        expect((await sent).status()).toBe(201);
        const activity = events.filter((event) => event.job_id === fixture.job).map((event) => JSON.parse(event.payload));
        expect(activity.length).toBeGreaterThan(0);
        expect(activity.every((payload) => payload.job_stage === 'annotation')).toBe(true);
        expect(activity.every((payload) => typeof payload.is_active === 'boolean')).toBe(true);
        expect(activity.some((payload) => payload.is_active)).toBe(true);

        await reviewer.bringToFront();
        const work = reviewer.getByTestId(`engagement-tabs-${fixture.engagement}`);
        await work.locator('[role="tab"][id$="-tab-activity"]').click();
        const table = reviewer.getByTestId('engagement-activity-table');
        await expect(table.locator(`#work-time-${fixture.annotator}-${fixture.job}-annotation`)).toBeVisible();
        await expect(table.locator(`#work-time-${fixture.reviewer}-${fixture.job}-validation`)).toBeVisible();
        await expect(table.locator(`#work-time-${fixture.annotator}-${fixture.job}-unclassified`)).toBeVisible();
        await reviewer.getByTestId('engagement-activity-refresh').click();
        await expect(reviewer.getByTestId('engagement-activity-refresh')).not.toHaveClass(/ant-btn-loading/);
        await reviewer.screenshot({ path: '../../../.state/rejected-worktime-browser/activity.png', animations: 'disabled' });
        await reviewer.setViewportSize({ width: 390, height: 844 });
        await table.scrollIntoViewIfNeeded();
        await reviewer.screenshot({ path: '../../../.state/rejected-worktime-browser/activity-mobile.png', animations: 'disabled' });
        expect(errors).toEqual([]);
    } finally {
        await annotatorContext.close();
        await reviewerContext.close();
    }
});
