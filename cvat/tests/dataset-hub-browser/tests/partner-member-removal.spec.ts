import { readFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { test, expect } from '@playwright/test';

test('partner administrators remove team accounts, see assignment conflicts and keep mobile actions accessible', async ({ browser }) => {
    const path = process.env.CVAT_PARTNER_REMOVAL_FIXTURE;
    test.skip(!path, 'Requires isolated Hub/CVAT partner accounts');
    const fixture: { tokens: { reviewer: string }; reviewer: number; annotator: number; job: number } =
        JSON.parse(readFileSync(path!, 'utf8'));
    const baseURL = process.env.CVAT_BROWSER_URL;
    if (!baseURL || new URL(baseURL).hostname !== '127.0.0.1') throw new Error('Use the isolated local partner preview');
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const headers = { Authorization: `Token ${fixture.tokens.reviewer}` };
    await context.route(`${new URL(baseURL).origin}/**`, (route) => route.continue({
        headers: { ...route.request().headers(), ...headers },
    }));
    const page = await context.newPage();
    page.setDefaultTimeout(15_000);
    let createdId: number | null = null;
    try {
        await page.goto('/partner');
        await page.getByTestId('partner-team-tab').click();
        await expect(page.getByTestId(`partner-delete-member-${fixture.reviewer}`)).toHaveCount(0);
        const annotator = page.getByTestId(`partner-image-annotator-${fixture.annotator}`);
        await annotator.getByTestId(`partner-delete-member-${fixture.annotator}`).click();
        await expect(page.getByTestId('partner-delete-member-dialog')).toBeVisible();
        await page.getByTestId('partner-delete-member-confirm').click();
        await expect(page.getByTestId('partner-delete-member-error')).toContainText(`#${fixture.job}`);
        await page.screenshot({ path: '../../../.state/partner-member-removal-browser/assignment-conflict.png' });
        await page.keyboard.press('Escape');
        await expect(page.getByTestId('partner-delete-member-dialog')).toBeHidden();

        await page.getByTestId('partner-add-member').click();
        const name = `reviewer-${randomUUID()}`;
        await page.getByTestId('partner-account-name').fill(name);
        await page.getByTestId('partner-account-username').fill(name);
        await page.getByTestId('partner-account-password').fill(`${randomUUID()}aA!9`);
        await page.getByTestId('partner-member-role').click();
        await page.keyboard.press('ArrowDown');
        await page.keyboard.press('Enter');
        const created = page.waitForResponse((response) =>
            new URL(response.url()).pathname === '/api/dataset-hub/v1/partner-portal/team' &&
            response.request().method() === 'POST');
        await page.getByTestId('partner-member-submit').click();
        const response = await created;
        expect(response.ok()).toBe(true);
        const team: { members: { id: number; name: string; reviewer: boolean }[] } = await response.json();
        const member = team.members.find((item) => item.name === name);
        expect(member?.reviewer).toBe(true);
        createdId = member!.id;
        const row = page.getByTestId(`partner-image-annotator-${createdId}`);
        await row.getByTestId(`partner-delete-member-${createdId}`).click();
        await expect(page.getByTestId('partner-delete-member-dialog')).toBeVisible();
        await page.getByTestId('partner-delete-member-confirm').click();
        await expect(page.getByTestId('partner-delete-member-dialog')).toBeHidden();
        await expect(row.getByTestId(`partner-delete-member-${createdId}`)).toHaveCount(0);
        await expect(row).toContainText('Đã xóa');
        const current = await page.request.get('/api/dataset-hub/v1/partner-portal/team', { headers });
        const data: { members: { id: number; active: boolean }[] } = await current.json();
        expect(data.members.find((item) => item.id === createdId)?.active).toBe(false);

        await page.setViewportSize({ width: 390, height: 844 });
        const card = page.getByTestId(`partner-performance-card-${fixture.annotator}`);
        await card.getByTestId(`partner-delete-member-${fixture.annotator}`).click();
        await expect(page.getByTestId('partner-delete-member-dialog')).toBeVisible();
        await expect(page.getByRole('dialog')).toHaveCSS('opacity', '1');
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.screenshot({ path: '../../../.state/partner-member-removal-browser/mobile-confirmation.png', animations: 'disabled' });
        const dialog = await page.getByTestId('partner-delete-member-dialog').boundingBox();
        expect(dialog!.x).toBeGreaterThanOrEqual(0);
        expect(dialog!.x + dialog!.width).toBeLessThanOrEqual(390);
        expect(dialog!.y).toBeGreaterThanOrEqual(0);
        expect(dialog!.y + dialog!.height).toBeLessThanOrEqual(844);
        await page.keyboard.press('Escape');
    } finally {
        if (createdId !== null) {
            const removed = await page.request.delete(`/api/dataset-hub/v1/partner-portal/team/${createdId}`, { headers });
            expect(removed.status()).toBe(204);
        }
        await context.close();
    }
});
