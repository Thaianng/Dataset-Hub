import { readFileSync } from 'node:fs';
import { test, expect, type Page } from '@playwright/test';

async function drawBox(page: Page): Promise<void> {
    const image = await page.locator('#cvat_canvas_background').boundingBox();
    if (!image || image.width < 100 || image.height < 100) throw new Error('The CVAT image is not ready');
    await page.mouse.click(image.x + image.width * 0.15, image.y + image.height * 0.3);
    await page.mouse.click(image.x + image.width * 0.55, image.y + image.height * 0.45);
    await expect(page.locator('.cvat_canvas_shape')).toHaveCount(1);
}

test('named KIE fields use Objects and the native box controls beside QA', async ({ page }) => {
    test.skip(!process.env.CVAT_KIE_BOX_FIXTURE, 'Requires an owned live Hub/CVAT fixture');
    test.setTimeout(180_000);
    page.setDefaultTimeout(20_000);
    const fixture: { base_url: string; token: string; dataset: string; task: number; job: number } =
        JSON.parse(readFileSync(process.env.CVAT_KIE_BOX_FIXTURE!, 'utf8'));
    if (!fixture.dataset || !Number.isInteger(fixture.task) || !Number.isInteger(fixture.job)) throw new Error('Invalid fixture');
    const headers = { Authorization: `${fixture.token.includes('.') ? 'Bearer' : 'Token'} ${fixture.token}` };
    await page.context().route(`${new URL(fixture.base_url).origin}/**`, (route) =>
        route.continue({ headers: { ...route.request().headers(), ...headers } }));
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.setViewportSize({ width: 1600, height: 1000 });
    await page.goto(`${fixture.base_url}/tasks/${fixture.task}/jobs/${fixture.job}`);
    await page.locator('#cvat_canvas_background').waitFor({ state: 'visible' });
    const names = page.locator('[data-testid^="object-label-"]');
    await expect(names).toHaveCount(2);
    await expect(page.locator('.cvat-canvas-annotation-frame-tags .ant-tag')).toHaveCount(0);
    await expect(page.getByTestId('document-unboxed-summary')).toHaveCount(0);
    await expect(page.getByTestId('document-mode-kie')).toHaveCount(0);
    const selected = await names.first().getAttribute('data-testid');
    if (!selected) throw new Error('The field has no stable ID');
    for (const width of [1600, 1024]) {
        await page.setViewportSize({ width, height: 1000 });
        for (const name of await names.all()) {
            await expect(name.locator('.cvat-label-color-dot')).toBeVisible();
            const text = await name.locator('.cvat-object-item-label-name').textContent();
            if (text === null) throw new Error('An unboxed field must contain its full label name');
            await expect(name).toHaveAttribute('title', text);
            expect(await name.evaluate(element => {
                const card = element.closest('.cvat-objects-sidebar-state-item');
                if (!card) throw new Error('An unboxed field must belong to an object card');
                const button = element.getBoundingClientRect();
                const bounds = card.getBoundingClientRect();
                return button.left >= bounds.left && button.right <= bounds.right &&
                    element.scrollWidth <= element.clientWidth;
            })).toBe(true);
        }
    }
    await page.screenshot({ path: '/tmp/kie-unboxed-labels.png' });
    await page.setViewportSize({ width: 1600, height: 1000 });
    await names.first().click();
    await expect(page.locator('.cvat_canvas_shape_drawing')).toHaveCount(1);
    await page.keyboard.press('Escape');
    await expect(page.locator('.cvat_canvas_shape_drawing')).toHaveCount(0);
    await expect(names).toHaveCount(2);
    await page.getByTestId(selected).click();
    await expect(page.locator('.cvat_canvas_shape_drawing')).toHaveCount(1);
    await drawBox(page);
    await expect(names).toHaveCount(1);
    await page.locator('.cvat-annotation-header-undo-button').click();
    await expect(names).toHaveCount(2);
    await expect(page.locator('.cvat_canvas_shape')).toHaveCount(0);
    await page.locator('.cvat-annotation-header-redo-button').click();
    await expect(names).toHaveCount(1);
    await expect(page.locator('.cvat_canvas_shape')).toHaveCount(1);
    const shapeId = await page.locator('.cvat_canvas_shape').getAttribute('id');
    if (!shapeId || !/^cvat_canvas_shape_[0-9]+$/.test(shapeId)) throw new Error('The native box has no stable ID');
    const state = shapeId.slice('cvat_canvas_shape_'.length);
    const card = page.locator(`#cvat-objects-sidebar-state-item-${state}`);
    await card.locator('[data-testid^="attribute-view-raw-"]').click();
    const content = card.locator('textarea[data-testid^="object-attribute-"]');
    await expect(content).toHaveCount(1);
    await content.fill('Corrected field value');
    const saved = page.waitForResponse((response) => response.url().includes(`/jobs/${fixture.job}/annotations`) &&
        ['PATCH', 'PUT'].includes(response.request().method()));
    await page.locator('.cvat-annotation-header-save-button').click();
    expect((await saved).ok()).toBe(true);
    const response = await page.request.get(`${fixture.base_url}/api/jobs/${fixture.job}/annotations`, { headers });
    expect(response.ok()).toBe(true);
    const native = await response.json();
    expect(native.shapes).toHaveLength(1);
    expect(native.tags).toHaveLength(2);
    expect(native.shapes[0].attributes.some((attribute: { value: string }) => attribute.value === 'Corrected field value')).toBe(true);
    await page.reload();
    await expect(names).toHaveCount(1);
    await expect(page.locator('.cvat_canvas_shape')).toHaveCount(1);
    const qaTab = page.getByTestId('document-label-tab');
    await expect(qaTab).toHaveText('QA');
    await page.locator('[role="tab"]').filter({ has: qaTab }).focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('[data-testid^="document-card-"]')).toHaveCount(1);
    await page.getByTestId('document-edit').click();
    await page.getByTestId('document-value').fill('Updated QA answer');
    await page.getByTestId('document-apply').click();
    await page.locator('.cvat-annotation-header-save-button').click();
    await page.screenshot({ path: '/tmp/kie-objects-qa.png' });
    await page.setViewportSize({ width: 1024, height: 768 });
    await expect(page.getByTestId('document-add')).toBeInViewport();
    await page.screenshot({ path: '/tmp/kie-objects-tablet.png' });
    expect(errors).toEqual([]);
});
