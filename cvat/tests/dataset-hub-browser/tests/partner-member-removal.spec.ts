import { readFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { test, expect } from '@playwright/test';

test('partner administrators delete accounts and retain unfinished job content and review decisions', async ({ browser }) => {
    const path = process.env.CVAT_PARTNER_REMOVAL_FIXTURE;
    test.skip(!path, 'Requires isolated Hub/CVAT partner accounts');
    const fixture: { tokens: { reviewer: string }; reviewer: number; annotator: number; job: number; engagement: number } =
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
        await expect(row).toHaveCount(0);
        const current = await page.request.get('/api/dataset-hub/v1/partner-portal/team', { headers });
        const data: { members: { id: number; active: boolean }[] } = await current.json();
        expect(data.members.some((item) => item.id === createdId)).toBe(false);
        createdId = null;

        const jobUrl = `/api/jobs/${fixture.job}`;
        const before = await (await page.request.get(jobUrl, { headers })).json();
        const labels = await (await page.request.get(`${jobUrl}/annotations`, { headers })).json();
        const reviewUrl = `/api/dataset-hub/v1/cvat/jobs/${fixture.job}/frames/0/review`;
        const decisions = await (await page.request.get(reviewUrl, { headers })).json();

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
        await page.getByTestId('partner-delete-member-confirm').click();
        await expect(page.getByTestId('partner-delete-member-dialog')).toBeHidden();
        await expect(card).toHaveCount(0);
        await expect(page.getByTestId('partner-delete-member-error')).toHaveCount(0);
        const afterResponse = await page.request.get(jobUrl, { headers });
        expect(afterResponse.ok()).toBe(true);
        const after = await afterResponse.json();
        expect(after.assignee).toBeNull();
        expect([after.stage, after.state, after.start_frame, after.stop_frame])
            .toEqual([before.stage, before.state, before.start_frame, before.stop_frame]);
        expect(await (await page.request.get(`${jobUrl}/annotations`, { headers })).json()).toEqual(labels);
        const reviewed = await (await page.request.get(reviewUrl, { headers })).json();
        expect([reviewed.accepted, reviewed.rejected, reviewed.pending, reviewed.history])
            .toEqual([decisions.accepted, decisions.rejected, decisions.pending, decisions.history]);
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.goto('/partner');
        await expect(page.getByTestId(`engagement-assignee-${fixture.job}`)).toBeVisible();
    } finally {
        if (createdId !== null) {
            const removed = await page.request.delete(`/api/dataset-hub/v1/partner-portal/team/${createdId}`, { headers });
            expect(removed.status()).toBe(204);
        }
        await context.close();
    }
});

test('partner administrators can permanently remove an account previously disabled by the old flow', async ({ browser }) => {
    const path = process.env.CVAT_PARTNER_REMOVAL_FIXTURE;
    test.skip(!path, 'Requires isolated Hub/CVAT partner accounts');
    const fixture: { tokens: { reviewer: string; admin: string } } = JSON.parse(readFileSync(path!, 'utf8'));
    const baseURL = process.env.CVAT_BROWSER_URL;
    if (!baseURL || new URL(baseURL).hostname !== '127.0.0.1') throw new Error('Use the isolated local partner preview');
    const context = await browser.newContext();
    const headers = { Authorization: `Token ${fixture.tokens.reviewer}` };
    const admin = { Authorization: `Token ${fixture.tokens.admin}` };
    const name = `disabled-${randomUUID()}`;
    let createdId: number | null = null;
    try {
        const created = await context.request.post(`${baseURL}/api/dataset-hub/v1/partner-portal/team`, {
            headers, data: { display_name: name, username: name, password: `${randomUUID()}aA!9`, email: '', reviewer: true },
        });
        expect(created.ok()).toBe(true);
        const team: { members: { id: number; name: string }[] } = await created.json();
        createdId = team.members.find((person) => person.name === name)!.id;
        const owner: { id: number } = await (await context.request.get(`${baseURL}/api/users/self`, { headers: admin })).json();
        const disabled = await context.request.patch(`${baseURL}/api/dataset-hub/accounts/${createdId}`, {
            headers: admin, data: { is_active: false, transfer_to: owner.id },
        });
        expect(disabled.status()).toBe(200);
        const inactive: { members: { id: number; active: boolean }[] } = await (await context.request.get(
            `${baseURL}/api/dataset-hub/v1/partner-portal/team`, { headers },
        )).json();
        expect(inactive.members.find((person) => person.id === createdId)?.active).toBe(false);
        await context.route(`${new URL(baseURL).origin}/**`, (route) => route.continue({
            headers: { ...route.request().headers(), ...headers },
        }));
        const page = await context.newPage();
        await page.goto('/partner');
        await page.getByTestId('partner-team-tab').click();
        const row = page.getByTestId(`partner-image-annotator-${createdId}`);
        await row.getByTestId(`partner-delete-member-${createdId}`).click();
        await page.getByTestId('partner-delete-member-confirm').click();
        await expect(page.getByTestId('partner-delete-member-dialog')).toBeHidden();
        await expect(row).toHaveCount(0);
        createdId = null;
    } finally {
        if (createdId !== null) {
            const removed = await context.request.delete(`${baseURL}/api/dataset-hub/v1/partner-portal/team/${createdId}`, { headers });
            expect(removed.status()).toBe(204);
        }
        await context.close();
    }
});
