import { readFileSync } from 'node:fs';
import { test, expect } from '@playwright/test';

test('assigned annotator opens a legacy KIE job, saves a field and reloads it', async ({ page }) => {
    test.skip(!process.env.CVAT_ANNOTATOR_JOB_FIXTURE, 'Requires a disposable assigned KIE job');
    test.setTimeout(120_000);
    const fixture: { base_url: string; admin_token: string; annotator_token: string; task: number; job: number } =
        JSON.parse(readFileSync(process.env.CVAT_ANNOTATOR_JOB_FIXTURE!, 'utf8'));
    if (!fixture.base_url || !fixture.annotator_token || !Number.isInteger(fixture.job)) {
        throw new Error('The fixture requires a Hub URL, annotator token and assigned job');
    }
    const headers = { Authorization: `Token ${fixture.annotator_token}` };
    await expect.poll(async () => {
        const response = await page.request.get(`${fixture.base_url}/api/dataset-hub/v1/cvat/tasks/${fixture.task}/sync`, {
            headers: { Authorization: `Token ${fixture.admin_token}` },
        });
        expect(response.status(), await response.text()).toBe(200);
        const state: { state: string; error: string | null } = await response.json();
        if (state.error) throw new Error(state.error);
        return state.state;
    }, { timeout: 60_000 }).toBe('synced');
    await page.context().route(`${new URL(fixture.base_url).origin}/**`, route =>
        route.continue({ headers: { ...route.request().headers(), ...headers } }));
    const errors: string[] = [];
    const forbidden: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('response', response => {
        if (response.status() === 403) forbidden.push(new URL(response.url()).pathname);
    });
    await page.setViewportSize({ width: 1600, height: 1000 });
    const prepared = page.waitForResponse(response => response.request().method() === 'POST'
        && response.url().endsWith(`/jobs/${fixture.job}/objects`));
    await page.goto(`${fixture.base_url}/tasks/${fixture.task}/jobs/${fixture.job}?frame=0`);
    const preparation = await prepared;
    expect(preparation.status(), await preparation.text()).toBe(200);
    expect(await preparation.json()).toEqual({ migrated: 1 });
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    await expect(page.locator('#cvat_canvas_shape_1')).toBeVisible();
    const card = page.locator('[id^="cvat-objects-sidebar-state-item-"]');
    await expect(card).toHaveCount(1);
    await card.locator('.cvat-objects-sidebar-state-item-collapse .ant-collapse-header').click();
    const content = card.locator('[data-testid^="object-attribute-"]');
    await expect(content).toHaveValue('Original assigned field');
    await content.fill('Field saved by annotator');
    const saved = page.waitForResponse(response => new URL(response.url()).pathname.endsWith(`/jobs/${fixture.job}/annotations`)
        && ['PUT', 'PATCH'].includes(response.request().method()));
    await page.locator('.cvat-annotation-header-save-button').click();
    const saving = await saved;
    expect(saving.status(), await saving.text()).toBe(200);
    const reloaded = page.waitForResponse(response => response.request().method() === 'POST'
        && response.url().endsWith(`/jobs/${fixture.job}/objects`));
    await page.reload();
    expect(await (await reloaded).json()).toEqual({ migrated: 0 });
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    await expect(page.locator('#cvat_canvas_shape_1')).toBeVisible();
    await expect(card).toHaveCount(1);
    await card.locator('.cvat-objects-sidebar-state-item-collapse .ant-collapse-header').click();
    await expect(content).toHaveValue('Field saved by annotator');
    const response = await page.request.get(`${fixture.base_url}/api/jobs/${fixture.job}/annotations`, { headers });
    expect(response.status(), await response.text()).toBe(200);
    const annotations: { shapes: { points: number[] }[] } = await response.json();
    expect(annotations.shapes.map(shape => shape.points)).toEqual([[5, 5, 30, 30]]);
    await expect(page.getByTestId('cvat-frame-confirm')).toBeDisabled();
    await page.screenshot({ path: '/tmp/annotator-job-access.png' });
    expect(forbidden).toEqual([]);
    expect(errors).toEqual([]);
});
