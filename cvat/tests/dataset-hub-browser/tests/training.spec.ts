import { test, expect } from '@playwright/test';
import fs from 'node:fs';

const fixturePath = process.env.TRAINING_FIXTURE;
if (!fixturePath) throw new Error('TRAINING_FIXTURE must point to disposable training test accounts');
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));

test('admin prepares a Coder training draft from an approved version and YAML', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1500, height: 1100 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const dataset = await (await page.request.get(`/api/dataset-hub/v1/datasets/${fixture.dataset}`)).json();
    await page.goto('/datasets');
    await page.getByTestId('hub-training').click();
    await expect(page.getByTestId('training-page')).toBeVisible();
    await expect(page.getByTestId('training-gpu-0')).toBeVisible({ timeout: 30000 });
    await expect(page.getByTestId('training-gpu-free')).toHaveText(/Dùng được \d+\/\d+ card/);
    await page.getByTestId('training-create').click();
    await page.getByTestId('training-name').fill('training-check-browser');
    await page.getByRole('combobox', { name: 'Bài toán' }).fill('KIE hóa đơn thử nghiệm');
    await page.getByTestId('training-add-source').click();
    const datasetInput = page.getByTestId('training-dataset-0').locator('input');
    await datasetInput.fill(dataset.pretty_name);
    await datasetInput.press('ArrowDown');
    await datasetInput.press('Enter');
    const versions = await (await page.request.get(`/api/dataset-hub/v1/datasets/${fixture.dataset}/versions`)).json();
    const index = versions.filter((version: { release_status: string }) => version.release_status === 'approved')
        .findIndex((version: { dataset_version: string }) => version.dataset_version === fixture.version);
    expect(index).toBeGreaterThanOrEqual(0);
    await page.getByTestId('training-version-0').click();
    const versionInput = page.getByTestId('training-version-0').locator('input');
    for (let n = 0; n < index; n++) await versionInput.press('ArrowDown');
    await versionInput.press('Enter');
    await page.getByTestId('training-yaml-file').setInputFiles({ name: 'train.yaml', mimeType: 'application/yaml',
        buffer: Buffer.from('model: Qwen/Qwen2.5-VL-3B-Instruct\ntuner_type: lora\nnum_train_epochs: 1\n') });
    await expect(page.getByTestId('training-yaml')).toHaveValue(/tuner_type: lora/);
    await expect(page.getByTestId('training-save')).toBeEnabled();
    const saved = page.waitForResponse((response) => response.url().endsWith('/v1/training/plans') && response.request().method() === 'POST');
    await page.getByTestId('training-save').click();
    const response = await saved;
    expect(response.status()).toBe(201);
    const plan = await response.json();
    expect(plan.sources[0].dataset_id).toBe(fixture.dataset);
    expect(plan.sources[0].version).toBe(fixture.version);
    await page.reload();
    await page.getByTestId(`training-reuse-${plan.id}`).click();
    await expect(page.getByTestId('training-name')).toHaveValue('training-check-browser · bản sao');
    await expect(page.getByRole('combobox', { name: 'Bài toán' })).toHaveValue('KIE hóa đơn thử nghiệm');
    await page.screenshot({ path: '/tmp/training-desktop.png', fullPage: true });
    await page.setViewportSize({ width: 600, height: 1000 });
    expect(await page.getByTestId('training-page').evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
    expect(errors).toEqual([]);
    await context.close();
});
