import { readFileSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { test, expect } from '@playwright/test';

test('partner reviewers download a complete performance workbook on desktop and mobile', async ({ browser }) => {
    const path = process.env.CVAT_PARTNER_REPORT_FIXTURE;
    test.skip(!path, 'Requires isolated Hub/CVAT partner accounts and real activity events');
    test.setTimeout(120_000);
    const fixture: { tokens: { reviewer: string; annotator: string }; engagement: number } =
        JSON.parse(readFileSync(path!, 'utf8'));
    const baseURL = process.env.CVAT_BROWSER_URL;
    if (!baseURL || new URL(baseURL).hostname !== '127.0.0.1') throw new Error('Use the isolated local partner preview');
    const folder = resolve('../../../.state/partner-performance-export-browser');
    mkdirSync(folder, { recursive: true });
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const headers = { Authorization: `Token ${fixture.tokens.reviewer}` };
    await context.route(`${new URL(baseURL).origin}/**`, (route) => route.continue({
        headers: { ...route.request().headers(), ...headers },
    }));
    const page = await context.newPage();
    page.setDefaultTimeout(20_000);
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const activity: string[] = [];
    page.on('request', (request) => {
        if (new URL(request.url()).pathname.endsWith('/activity')) activity.push(request.url());
    });
    try {
        await page.goto('/partner');
        expect(errors).toEqual([]);
        await page.getByTestId('partner-team-tab').click();
        await expect(page.getByTestId('partner-performance-export')).toBeVisible();
        const log = await page.request.get(`/api/dataset-hub/v1/engagements/${fixture.engagement}/activity?days=7&page=1`, { headers });
        expect(log.ok()).toBe(true);
        const firstPage: { total: number } = await log.json();
        const downloaded = page.waitForEvent('download');
        await page.getByTestId('partner-performance-export').click();
        const workbook = await downloaded;
        expect(workbook.suggestedFilename()).toMatch(/^hieu-suat-.+\.xlsx$/);
        await workbook.saveAs(resolve(folder, 'performance.xlsx'));
        const bytes = readFileSync(resolve(folder, 'performance.xlsx'));
        // An xlsx is a zip archive.
        expect(bytes.subarray(0, 2).toString()).toBe('PK');
        expect(bytes.length).toBeGreaterThan(5000);
        expect(activity.some((url) => new URL(url).searchParams.get('days') === '7')).toBe(true);
        for (let index = 1; index <= Math.ceil(firstPage.total / 20); index++) {
            expect(activity.some((url) => new URL(url).searchParams.get('page') === String(index))).toBe(true);
        }
        await expect(page.getByTestId('partner-performance-export-error')).toHaveCount(0);
        await page.screenshot({ path: resolve(folder, 'desktop-export.png'), animations: 'disabled' });

        await page.setViewportSize({ width: 390, height: 844 });
        await page.getByTestId('partner-performance-period').click();
        await page.keyboard.press('ArrowDown');
        await page.keyboard.press('Enter');
        const mobileDownload = page.waitForEvent('download');
        await page.getByTestId('partner-performance-export').click();
        await (await mobileDownload).saveAs(resolve(folder, 'performance-mobile.xlsx'));
        expect(activity.some((url) => new URL(url).searchParams.get('days') === '30')).toBe(true);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.getByTestId('partner-performance-export').scrollIntoViewIfNeeded();
        await page.screenshot({ path: resolve(folder, 'mobile-export.png'), animations: 'disabled' });

        await page.setViewportSize({ width: 1440, height: 1000 });
        await page.goto('/partner');
        await page.getByTestId(`engagement-performance-tab-${fixture.engagement}`).click();
        const scoped = page.waitForEvent('download');
        await page.getByTestId(`engagement-work-${fixture.engagement}`).getByTestId('partner-performance-export').click();
        await (await scoped).saveAs(resolve(folder, 'performance-engagement.xlsx'));
        expect(errors).toEqual([]);
    } finally { await context.close(); }

    const annotator = await browser.newContext();
    await annotator.route(`${new URL(baseURL).origin}/**`, (route) => route.continue({
        headers: { ...route.request().headers(), Authorization: `Token ${fixture.tokens.annotator}` },
    }));
    try {
        const memberPage = await annotator.newPage();
        await memberPage.goto('/partner');
        await expect(memberPage.getByTestId('partner-portal')).toBeVisible();
        await expect(memberPage.getByTestId('partner-performance-export')).toHaveCount(0);
    } finally { await annotator.close(); }
});
