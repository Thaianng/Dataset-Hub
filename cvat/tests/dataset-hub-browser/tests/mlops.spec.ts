import { test, expect } from '@playwright/test';
import fs from 'node:fs';

const fixturePath = process.env.MLOPS_FIXTURE;
if (!fixturePath) throw new Error('MLOPS_FIXTURE must point to disposable admin/user test credentials');
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));

test('IVP registry, Infer navigation and unreleased checkpoint stay consistent', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const registry = await page.request.get('/api/dataset-hub/v1/mlops/models');
    expect(registry.status()).toBe(200);
    expect((await page.request.get('/api/dataset-hub/v1/mlops/endpoints')).status()).toBe(200);
    const publications = await (await page.request.get('/api/dataset-hub/v1/mlops/publications')).json();
    const publication = publications.find((item: { run_name: string }) => item.run_name === fixture.publication_run);
    expect(publication.state).toBe('uploaded');
    const release = await page.request.post(`/api/dataset-hub/v1/training/runs/${fixture.publication_run}/release`);
    expect(release.status()).toBe(409);
    await page.goto(`/training?run=${encodeURIComponent(fixture.publication_run)}`);
    await expect(page.getByTestId('publication-state')).toBeVisible({ timeout: 30000 });
    await expect(page.getByTestId('publication-release')).toHaveCount(0);
    const deploymentResponse = page.waitForResponse((response) => response.url().endsWith('/v1/mlops/deployments'));
    await page.getByTestId('publication-infer').click();
    await expect(page.getByTestId('infer-page')).toBeVisible();
    const deploymentStatus = (await deploymentResponse).status();
    expect([200, 424]).toContain(deploymentStatus);
    if (deploymentStatus === 424) await expect(page.getByTestId('infer-connection-error')).toBeVisible();
    await expect(page.getByTestId('hub-infer')).toHaveAttribute('aria-current', 'page');
    await page.getByTestId('infer-settings-toggle').click();
    await page.getByTestId('infer-prompt').fill('Describe this document.');
    await expect(page.getByTestId('infer-submit')).toBeDisabled();
    await page.getByTestId('infer-image').setInputFiles({ name: 'invalid.txt', mimeType: 'text/plain', buffer: Buffer.from('not an image') });
    await expect(page.getByTestId('infer-input-error')).toBeVisible();
    await page.screenshot({ path: '/tmp/mlops-infer-desktop.png', fullPage: true });
    await page.setViewportSize({ width: 600, height: 1000 });
    expect(await page.getByTestId('infer-page').evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
    await page.reload();
    await expect(page.getByTestId('infer-page')).toBeVisible();
    expect(errors).toEqual([]);
    await context.close();

    const ordinary = await browser.newContext({ extraHTTPHeaders: { Authorization: `Token ${fixture.user_token}` } });
    for (const path of ['connection', 'models', 'deployments', 'templates', 'publications', 'endpoints', 'infer-runs']) {
        expect((await ordinary.request.get(`/api/dataset-hub/v1/mlops/${path}`)).status()).toBe(403);
    }
    for (const path of ['kie-prompt', 'infer']) {
        expect((await ordinary.request.post(`/api/dataset-hub/v1/mlops/${path}`, { data: {} })).status()).toBe(403);
    }
    await ordinary.close();
});
