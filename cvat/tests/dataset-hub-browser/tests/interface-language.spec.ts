import { readFileSync } from 'node:fs';
import { isDeepStrictEqual } from 'node:util';
import { test, expect } from '@playwright/test';

test.use({ storageState: process.env.CVAT_BROWSER_STORAGE_STATE });

test('language choice persists between Hub and CVAT without changing annotation data', async ({ page, context }) => {
    test.setTimeout(120000);
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const preview = process.env.CVAT_UI_PREVIEW_URL;
    if (preview) {
        const origin = new URL(test.info().project.use.baseURL as string).origin;
        await context.route(`${origin}/**`, async (route) => {
            const url = new URL(route.request().url());
            if (/^\/(api|static|analytics|admin)\//.test(url.pathname)) {
                await route.continue();
                return;
            }
            const path = url.pathname.startsWith('/assets/') ? url.pathname : '/index.html';
            const response = await route.fetch({ url: `${preview}${path}${url.search}`, headers: {} });
            await route.fulfill({ response });
        });
    }

    if (!process.env.CVAT_BROWSER_STORAGE_STATE) {
        const credentials: { username: string; password: string } = JSON.parse(readFileSync(
            process.env.CVAT_INTEGRATION_ADMIN || new URL('../../../../.state/cvat-bootstrap.json', import.meta.url),
            'utf8',
        ));
        if (typeof credentials.username !== 'string' || typeof credentials.password !== 'string') {
            throw new TypeError('Browser test credentials must contain username and password strings.');
        }
        await page.goto('/auth/login?next=/datasets');
        await page.locator('#credential').fill(credentials.username);
        await page.locator('#password').fill(credentials.password);
        await page.locator('button[type="submit"]').click();
        await expect(page).toHaveURL(/\/datasets$/);
    } else {
        await page.goto('/datasets');
    }

    await expect(page.locator('html')).toHaveAttribute('lang', 'vi');
    await expect(page.getByTestId('hub-create-dataset')).toHaveText('Tạo bộ dữ liệu');
    await page.getByTestId('interface-language').click();
    await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)')
        .getByTestId('interface-language-en').click();
    await page.getByTestId('interface-language-cancel').click();
    await expect(page.locator('html')).toHaveAttribute('lang', 'vi');
    await expect(page).not.toHaveURL(/uiLanguage=en/);

    await page.getByTestId('interface-language').click();
    await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)')
        .getByTestId('interface-language-en').click();
    await page.getByTestId('interface-language-confirm').click();
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');
    await expect(page.getByTestId('hub-create-dataset')).toHaveText('Create dataset');
    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');

    const response = await page.request.get('/api/jobs?page_size=100');
    expect(response.status()).toBe(200);
    const jobs: { results: { id: number; task_id: number; type: string }[] } = await response.json();
    expect(Array.isArray(jobs.results), 'GET /api/jobs must return a results array').toBe(true);
    for (const item of jobs.results) {
        expect(Number.isSafeInteger(item.id) && Number.isSafeInteger(item.task_id), 'Job and task IDs must be integers').toBe(true);
        expect(typeof item.type, 'Each job must include its type').toBe('string');
    }
    const job = jobs.results.find((item) => item.type === 'annotation');
    if (!job) throw new Error('Language integration test requires an existing annotation job.');
    await page.goto(`/tasks/${job.task_id}/jobs/${job.id}`);
    await expect(page.locator('#cvat_canvas_content')).toBeVisible({ timeout: 60000 });
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');
    await expect(page.locator('.cvat-annotation-header-save-button')).toContainText('Save');
    await page.getByTestId('annotation-menu').click();
    await page.getByTestId('annotation-import-open').click();
    await expect(page.getByTestId('annotation-import-title')).toContainText('Import annotation to Job #');
    await page.getByTestId('annotation-import-cancel').click();
    await page.getByTestId('annotation-menu').click();
    await page.getByTestId('annotation-export-open').click();
    await expect(page.getByTestId('annotation-export-title')).toHaveText('Export Job as a dataset');
    await page.getByTestId('annotation-export-cancel').click();
    const before = await page.request.get(`/api/jobs/${job.id}/annotations`);
    expect(before.status()).toBe(200);
    const annotations: object = await before.json();

    await page.getByTestId('interface-language').click();
    await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)')
        .getByTestId('interface-language-vi').click();
    await page.getByTestId('interface-language-confirm').click();
    await expect(page.locator('html')).toHaveAttribute('lang', 'vi');
    await expect(page.locator('#cvat_canvas_content')).toBeVisible({ timeout: 60000 });
    await expect(page.locator('.cvat-annotation-header-save-button')).toContainText('Lưu');
    const after = await page.request.get(`/api/jobs/${job.id}/annotations`);
    expect(after.status()).toBe(200);
    expect(isDeepStrictEqual(await after.json(), annotations), 'Language switching must preserve annotation data').toBe(true);
    await page.getByTestId('workspace-switch').click();
    await expect(page.getByTestId('hub-create-dataset')).toHaveText('Tạo bộ dữ liệu');
    expect(errors).toEqual([]);
});
