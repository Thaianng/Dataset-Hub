import { readFileSync } from 'node:fs';
import { test, expect as testExpect } from '@playwright/test';

const expect = testExpect.configure({ timeout: 30_000 });

type Fixture = { base_url: string; dataset: string; image_hash: string; admin_token: string };

test('document KIE and page detection remain accessible in separate image panels', async ({ page }) => {
    test.skip(!process.env.CVAT_MIXED_LABEL_FIXTURE, 'Requires a dataset image with document KIE and detection');
    test.setTimeout(90_000);
    const fixture: Fixture = JSON.parse(readFileSync(process.env.CVAT_MIXED_LABEL_FIXTURE!, 'utf8'));
    if (!fixture.base_url || !fixture.dataset || !fixture.image_hash || !fixture.admin_token) {
        throw new Error('Invalid mixed document label fixture');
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
    const blocks = page.getByTestId('infer-blocks');
    const canvas = page.getByTestId('image-label-canvas').locator('img');
    await expect(page.getByTestId('image-panel-blocks')).toBeVisible();
    await expect(blocks).toBeVisible();
    const bounds = await blocks.boundingBox();
    const side = await page.getByRole('complementary', { name: 'Nhãn của ảnh' }).boundingBox();
    if (!bounds || !side) throw new Error('Detection list or sidebar has no visible bounds');
    expect(bounds.y).toBeLessThan(side.y + side.height);
    const canvasLabel = await canvas.getAttribute('alt');
    if (!canvasLabel) throw new Error('Image canvas is missing its label count');
    await expect(page.getByTestId('document-kie-context')).toHaveCount(0);
    await page.getByTestId('image-panel-kie').click();
    await expect(page.getByTestId('document-kie-context')).toBeVisible();
    await expect(blocks).toHaveCount(0);
    await expect(canvas).not.toHaveAttribute('alt', canvasLabel);
    await page.getByTestId('image-panel-blocks').click();
    await expect(blocks).toBeVisible();
    await expect(canvas).toHaveAttribute('alt', canvasLabel);
    await expect(page.getByTestId('image-label-error')).toHaveCount(0);
    expect(errors).toEqual([]);
});
