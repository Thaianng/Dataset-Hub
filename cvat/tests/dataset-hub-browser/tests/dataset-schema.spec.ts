import { readFileSync } from 'node:fs';
import { test, expect as testExpect } from '@playwright/test';

const expect = testExpect.configure({ timeout: 30_000 });
type Fixture = { base_url: string; dataset: string; empty_dataset: string; dataset_slug: string;
    image_hash: string; admin_token: string; schema_path: string; task: number; job: number };

test('dataset KIE schema works before labels and updates all document pages', async ({ page }) => {
    test.skip(!process.env.CVAT_DATASET_SCHEMA_FIXTURE, 'Requires isolated dataset schema fixtures');
    test.setTimeout(180_000);
    const fixture: Fixture = JSON.parse(readFileSync(process.env.CVAT_DATASET_SCHEMA_FIXTURE!, 'utf8'));
    if (!fixture.dataset_slug.startsWith('dataset-schema-check-') || !fixture.admin_token) {
        throw new Error('Dataset schema tests require isolated dataset-schema-check fixtures');
    }
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.context().route(`${new URL(fixture.base_url).origin}/**`, route => route.continue({
        headers: { ...route.request().headers(), Authorization: `Token ${fixture.admin_token}` },
    }));
    await page.setViewportSize({ width: 1600, height: 1000 });
    await page.goto(`${fixture.base_url}/datasets/${fixture.empty_dataset}`);
    await page.getByTestId('dataset-schema-open').click();
    const dialog = page.getByTestId('dataset-schema-dialog');
    await expect(dialog.getByTestId('dataset-schema-upload')).toBeEnabled();
    await dialog.getByTestId('dataset-schema-file').setInputFiles(fixture.schema_path);
    await expect(dialog.getByTestId('dataset-schema-preview')).toContainText('Dataset browser upload');
    await expect(dialog.getByTestId('dataset-schema-error')).toHaveCount(0);
    await expect(dialog.getByRole('dialog')).toHaveCSS('opacity', '1');
    await page.screenshot({ path: '.state/dataset-schema-20261023/schema-desktop.png', animations: 'disabled' });
    await dialog.getByTestId('dataset-schema-apply').click();
    await expect(dialog).toHaveCount(0);
    await page.getByTestId('dataset-schema-open').click();
    await expect(dialog.getByTestId('dataset-schema-preview')).toContainText('Dataset browser upload');

    await page.goto(`${fixture.base_url}/datasets/${fixture.dataset}`);
    await page.getByTestId('dataset-schema-open').click();
    await expect(dialog.getByTestId('dataset-schema-preview')).toContainText('Original shared schema');
    await dialog.getByTestId('dataset-schema-file').setInputFiles(fixture.schema_path);
    await dialog.getByTestId('dataset-schema-apply').click();
    await expect(dialog).toHaveCount(0);
    await page.getByTestId('viewer-mode-table').click();
    await page.getByTestId(`image-open-${fixture.image_hash}`).click();
    const shared = page.getByTestId('document-kie-context');
    await expect(shared.getByTestId('kie-schema-upload')).toHaveCount(0);
    await expect(shared.locator('input[type="file"]')).toHaveCount(0);
    const schema = shared.getByTestId('image-kie-schema');
    await expect(schema).toBeVisible();
    if (await schema.getAttribute('aria-checked') !== 'true') await schema.click();
    await expect(shared.getByTestId('image-kie-schema-table')).toContainText('Dataset browser upload');
    await page.getByTestId('image-page-3').click();
    await expect(shared.getByTestId('image-kie-schema-table')).toContainText('Dataset browser upload');
    await page.goto(`${fixture.base_url}/tasks/${fixture.task}/jobs/${fixture.job}?frame=2`);
    await expect(shared.getByTestId('image-kie-schema-table')).toContainText('Dataset browser upload');

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`${fixture.base_url}/datasets/${fixture.empty_dataset}`);
    await page.getByTestId('dataset-schema-open').click();
    await expect(dialog.getByTestId('dataset-schema-preview')).toContainText('Dataset browser upload');
    const panel = dialog.getByRole('dialog');
    await expect(panel).toHaveCSS('opacity', '1');
    const bounds = await panel.boundingBox();
    expect(bounds).not.toBeNull();
    expect(bounds!.x).toBeGreaterThanOrEqual(0);
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
    expect(await panel.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
    await page.screenshot({ path: '.state/dataset-schema-20261023/schema-mobile.png', animations: 'disabled' });
    expect(errors).toEqual([]);
});
