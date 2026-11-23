import { readFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { test, expect } from '@playwright/test';

const fixturePath = process.env.PARTNER_PORTAL_FIXTURE;
if (!fixturePath) throw new Error('PARTNER_PORTAL_FIXTURE must point to an isolated partner fixture');
const fixture: { admin_token: string; partner_token: string; engagement_id: number } = JSON.parse(readFileSync(fixturePath, 'utf8'));

test('internal partner management and external work portal remain separate', async ({ browser }) => {
    const admin = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await admin.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto('/admin/partners');
    await expect(page.getByTestId('partner-management')).toBeVisible();
    await expect(page.getByTestId('partner-create')).toBeVisible();
    await page.getByTestId(`engagement-open-${fixture.engagement_id}`).click();
    const engagement = page.getByTestId(`engagement-work-${fixture.engagement_id}`);
    await expect(engagement).toBeVisible();
    await expect(engagement.locator('[data-testid^="engagement-assignee-"] input').first()).toBeDisabled();
    await page.screenshot({ path: fileURLToPath(new URL('../../../../.state/partner-portal/internal.png', import.meta.url)), fullPage: true, animations: 'disabled' });
    expect(errors).toEqual([]);
    await admin.close();

    const partner = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${fixture.partner_token}` } });
    const work = await partner.newPage();
    work.on('pageerror', (error) => errors.push(error.message));
    await work.goto('/datasets');
    await expect(work).toHaveURL(/\/partner$/);
    await expect(work.getByTestId('partner-provision')).toBeVisible();
    await expect(work.getByTestId('hub-accounts')).toHaveCount(0);
    await expect(work.getByTestId('partner-management')).toHaveCount(0);
    await work.getByTestId('partner-provision').click();
    await expect(work.getByTestId('partner-provision-count')).toBeVisible();
    await work.locator('.ant-modal-close').click();
    for (const width of [1440, 768, 390]) {
        await work.setViewportSize({ width, height: 900 });
        await work.screenshot({ path: fileURLToPath(new URL(`../../../../.state/partner-portal/work-${width}.png`, import.meta.url)), fullPage: true, animations: 'disabled' });
        expect(await work.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false);
    }
    await work.locator('[role="tab"][id$="-tab-team"]').click();
    await work.getByTestId('partner-add-member').click();
    const name = `ui-partner-${randomUUID().slice(0, 8)}`;
    await work.getByTestId('partner-account-name').fill(name);
    await work.getByTestId('partner-account-username').fill(name);
    await work.getByTestId('partner-account-password').fill(`Temporary!${randomUUID()}`);
    const saved = work.waitForResponse((response) => response.url().endsWith('/partner-portal/team') && response.request().method() === 'POST');
    await work.getByTestId('partner-member-submit').click();
    const created = await saved;
    expect(created.status()).toBe(200);
    const team: { members: { id: number; name: string }[] } = await created.json();
    const member = team.members.find((entry) => entry.name === name);
    expect(member).toBeDefined();
    await expect(work.locator('.ant-modal')).toHaveCount(0);
    for (const width of [1440, 768, 390]) {
        await work.setViewportSize({ width, height: 900 });
        const search = work.getByTestId('partner-member-search');
        const result = work.getByTestId(width < 576 ? `partner-performance-card-${member!.id}` : `partner-image-annotator-${member!.id}`);
        await search.fill('no-matching-team-member');
        await expect(result).toHaveCount(0);
        await search.fill(name);
        await expect(result).toBeVisible();
        await search.clear();
        await work.screenshot({ path: fileURLToPath(new URL(`../../../../.state/partner-portal/portal-${width}.png`, import.meta.url)), fullPage: true, animations: 'disabled' });
        const overflow = await work.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
        expect(overflow).toBe(false);
    }
    expect(errors).toEqual([]);
    await partner.close();
});
