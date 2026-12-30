import { readFileSync } from 'node:fs';
import { test, expect, type Browser, type Page } from '@playwright/test';

interface Fixture { dataset: string; password: string; admin: string; owner: string; guest: string }

async function openPersonnel(browser: Browser, fixture: Fixture, username: string, width = 1440): Promise<Page> {
    const context = await browser.newContext({ viewport: { width, height: 900 } });
    const page = await context.newPage();
    page.setDefaultTimeout(15_000);
    await page.goto('/auth/login');
    await page.locator('#credential').fill(username);
    await page.locator('#password').fill(fixture.password);
    const signedIn = page.waitForResponse((response) => response.url().includes('/api/auth/login'));
    await page.locator('button[type="submit"]').click();
    expect((await signedIn).ok()).toBe(true);
    await expect(page).not.toHaveURL(/auth\/login/);
    await page.goto(`/datasets/${fixture.dataset}?tab=members`);
    return page;
}

test('access to a dataset handed to a partner is still granted and removed in its personnel tab', async ({ browser }) => {
    const path = process.env.CVAT_PARTNER_ACCESS_FIXTURE;
    test.skip(!path, 'Requires an isolated dataset with an open partner engagement');
    const fixture: Fixture = JSON.parse(readFileSync(path!, 'utf8'));
    const datasetUrl = `/api/dataset-hub/v1/datasets/${fixture.dataset}`;

    const guest = await openPersonnel(browser, fixture, fixture.guest);
    expect((await guest.request.get(datasetUrl)).status()).toBe(403);

    const owner = await openPersonnel(browser, fixture, fixture.owner);
    await expect(owner.getByTestId('dataset-partner-work')).toBeVisible();
    await owner.getByTestId('member-invite-open').click();
    await owner.getByTestId('member-invite-name').fill(fixture.guest);
    await owner.getByTestId('member-invite-submit').click();
    const row = owner.locator('.sharing-member-row', { hasText: fixture.guest });
    await expect(row).toBeVisible();
    await expect(row.locator('select')).toHaveValue('viewer');

    // A viewer reads the dataset but is not offered access management.
    expect((await guest.request.get(datasetUrl)).status()).toBe(200);
    await guest.reload();
    await expect(guest.getByTestId('dataset-partner-work')).toBeVisible();
    await expect(guest.getByTestId('member-invite-open')).toHaveCount(0);

    const admin = await openPersonnel(browser, fixture, fixture.admin, 390);
    const adminRow = admin.locator('.sharing-member-row', { hasText: fixture.guest });
    await expect(adminRow).toBeVisible();
    expect(await admin.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await admin.screenshot({ path: '../../../.state/partner-dataset-access-390.png', fullPage: true });
    await owner.screenshot({ path: '../../../.state/partner-dataset-access-1440.png', fullPage: true });
    await adminRow.locator('.sharing-remove-button').click();
    await expect(adminRow).toHaveCount(0);
    expect((await guest.request.get(datasetUrl)).status()).toBe(403);
});
