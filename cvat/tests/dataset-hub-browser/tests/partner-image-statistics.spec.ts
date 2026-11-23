import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test, expect } from '@playwright/test';

const fixturePath = process.env.PARTNER_IMAGE_FIXTURE;
if (!fixturePath) throw new Error('PARTNER_IMAGE_FIXTURE must point to an isolated image-review fixture');
const fixture: {
    partner: number; engagement: number; reviewer: number; annotator: number;
    tokens: { admin: string; reviewer: string };
} = JSON.parse(readFileSync(fixturePath, 'utf8'));

test('partner image counts and annotator outcomes agree across Hub and partner portal', async ({ browser }) => {
    const errors: string[] = [];
    const adminContext = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${fixture.tokens.admin}` } });
    const page = await adminContext.newPage();
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto('/admin/partners');
    await expect(page.getByTestId(`engagement-open-${fixture.engagement}`)).toBeVisible();
    await page.screenshot({
        path: fileURLToPath(new URL('../../../../.state/partner-workspace-browser/management.png', import.meta.url)),
        fullPage: true, animations: 'disabled',
    });
    await page.getByTestId(`engagement-open-${fixture.engagement}`).click();
    await expect(page.getByTestId('partner-image-delivered')).toHaveText('4');
    await expect(page.getByTestId('partner-image-assigned')).toHaveText('3');
    await expect(page.getByTestId('partner-image-accepted')).toHaveText('2');
    await expect(page.getByTestId('partner-image-rejected')).toHaveText('1');
    await expect(page.getByTestId('partner-image-unlabeled')).toHaveText('1');
    const delivered = await page.getByTestId('partner-image-delivered').boundingBox();
    const assigned = await page.getByTestId('partner-image-assigned').boundingBox();
    expect(delivered && assigned && assigned.x > delivered.x && Math.abs(assigned.y - delivered.y) < 1).toBe(true);
    await page.getByTestId(`engagement-tabs-${fixture.engagement}`).locator('[role="tab"][id$="-tab-performance"]').click();
    await expect(page.getByTestId(`partner-image-${fixture.annotator}-accepted_images`)).toHaveText('1');
    await expect(page.getByTestId(`partner-image-${fixture.annotator}-returned_images`)).toHaveText('1');
    await expect(page.getByTestId(`partner-image-${fixture.reviewer}-rejected_images`)).toHaveText('1');
    await page.getByTestId(`engagement-open-${fixture.engagement}`).click();
    await expect(page.getByTestId(`engagement-work-${fixture.engagement}`)).toBeHidden();
    await page.locator('[role="tab"][id$="-tab-partners"]').click();
    await page.getByTestId(`partner-performance-${fixture.partner}`).click();
    await expect(page.getByTestId('partner-statistics-detail')).toBeVisible();
    await expect(page.getByTestId('partner-image-delivered')).toHaveText('4');
    await expect(page.getByTestId(`partner-image-${fixture.annotator}-unlabeled_images`)).toHaveText('1');
    await page.getByTestId('partner-statistics-detail').locator('[role="tab"][id$="-tab-datasets"]').click();
    await expect(page.getByTestId(`partner-dataset-${fixture.engagement}`)).toBeVisible();
    await page.getByTestId('partner-statistics-detail').locator('[role="tab"][id$="-tab-performance"]').click();
    await page.screenshot({
        path: fileURLToPath(new URL('../../../../.state/partner-workspace-browser/internal.png', import.meta.url)),
        fullPage: true, animations: 'disabled',
    });
    await adminContext.close();

    const partnerContext = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${fixture.tokens.reviewer}` } });
    const portal = await partnerContext.newPage();
    portal.on('pageerror', (error) => errors.push(error.message));
    await portal.goto('/partner');
    await expect(portal.getByTestId('partner-image-delivered')).toHaveText('4');
    await expect(portal.getByTestId('partner-image-accepted')).toHaveText('2');
    await portal.locator('[role="tab"][id$="-tab-team"]').click();
    for (const width of [1440, 768, 390]) {
        await portal.setViewportSize({ width, height: 900 });
        await expect(portal.getByTestId('partner-image-unlabeled')).toHaveText('1');
        if (width < 576) {
            await expect(portal.getByTestId('partner-performance-cards')).toBeVisible();
            await expect(portal.getByTestId(`partner-image-card-${fixture.annotator}-returned_images`)).toHaveText('1');
            await expect(portal.getByTestId(`partner-image-card-${fixture.annotator}-accepted_images`)).toHaveText('1');
            await expect(portal.getByTestId(`partner-image-card-${fixture.reviewer}-rejected_images`)).toHaveText('1');
            await portal.getByTestId('partner-performance-cards').locator('li').last().scrollIntoViewIfNeeded();
            await expect(portal.getByTestId('partner-performance-cards').locator('li').last()).toBeInViewport();
            await portal.getByTestId('partner-refresh').scrollIntoViewIfNeeded();
        } else {
            await expect(portal.getByTestId('partner-performance-cards')).toBeHidden();
            await expect(portal.getByTestId(`partner-image-${fixture.annotator}-returned_images`)).toHaveText('1');
        }
        await portal.screenshot({
            path: fileURLToPath(new URL(`../../../../.state/partner-workspace-browser/team-${width}.png`, import.meta.url)),
            fullPage: true, animations: 'disabled',
        });
        expect(await portal.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false);
    }
    expect(errors).toEqual([]);
    await partnerContext.close();
});
