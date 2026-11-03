import { readFileSync } from 'node:fs';
import { test, expect as testExpect } from '@playwright/test';

const expect = testExpect.configure({ timeout: 30_000 });

type Fixture = { base_url: string; dataset: string; task: number; job: number; admin_token: string;
    image_hash: string; expected_text: string };

test('shared document KIE survives page navigation in Hub and native CVAT', async ({ page }) => {
    test.skip(!process.env.CVAT_DOCUMENT_KIE_FIXTURE, 'Requires an isolated three-page document KIE fixture');
    test.setTimeout(120_000);
    page.setDefaultTimeout(30_000);
    const fixture: Fixture = JSON.parse(readFileSync(process.env.CVAT_DOCUMENT_KIE_FIXTURE!, 'utf8'));
    if (!fixture.dataset || !Number.isInteger(fixture.job) || !Number.isInteger(fixture.task) ||
        !fixture.admin_token || !fixture.image_hash || !fixture.expected_text) {
        throw new Error('Invalid document KIE browser fixture');
    }
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.context().route(`${new URL(fixture.base_url).origin}/**`, route => route.continue({
        headers: { ...route.request().headers(), Authorization: `Token ${fixture.admin_token}` },
    }));
    await page.setViewportSize({ width: 1600, height: 1050 });
    await page.goto(`${fixture.base_url}/datasets/${fixture.dataset}`);
    await page.getByTestId('viewer-mode-table').click();
    await page.getByTestId(`image-open-${fixture.image_hash}`).click();
    const context = page.getByTestId('document-kie-context');
    await expect(context).toBeVisible();
    await expect(context).toContainText(fixture.expected_text);
    const answer = await context.innerText();
    await page.getByTestId('image-page-3').click();
    await expect(page.getByTestId('image-page-3')).toHaveAttribute('aria-current', 'page');
    await expect(context).toHaveText(answer, { useInnerText: true });
    await expect(page.getByTestId('image-label-error')).toHaveCount(0);
    for (const frame of [0, 2]) {
        await page.goto(`${fixture.base_url}/tasks/${fixture.task}/jobs/${fixture.job}?frame=${frame}`);
        await expect(context).toBeVisible({ timeout: 30_000 });
        await expect(context).toContainText(fixture.expected_text);
        await expect(page.getByTestId('document-kie-error')).toHaveCount(0);
        const bounds = await context.boundingBox();
        if (!bounds) throw new Error('Document KIE panel has no visible bounds');
        expect(bounds.width).toBeLessThan(330);
        expect(bounds.x + bounds.width).toBeLessThanOrEqual(1600);
    }
    expect(errors).toEqual([]);
});
