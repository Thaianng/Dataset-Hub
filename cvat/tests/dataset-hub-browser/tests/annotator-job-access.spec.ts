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
    const unsafeRequests: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
        if (request.url().includes('cvat-label-unsafe')) unsafeRequests.push(request.url());
    });
    page.on('response', response => {
        if (response.status() === 403) forbidden.push(new URL(response.url()).pathname);
    });
    await page.setViewportSize({ width: 1600, height: 1000 });
    const prepared = page.waitForResponse(response => response.request().method() === 'POST'
        && response.url().endsWith(`/jobs/${fixture.job}/objects`));
    await page.goto(`${fixture.base_url}/tasks/${fixture.task}/jobs/${fixture.job}?frame=0`);
    const preparation = await prepared;
    expect(preparation.status(), await preparation.text()).toBe(200);
    expect(await preparation.json()).toMatchObject({ migrated: 1, task_categories: expect.any(Array) });
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    await expect(page.locator('#cvat_canvas_shape_1')).toBeVisible();
    const card = page.locator('[id^="cvat-objects-sidebar-state-item-"]');
    await expect(card).toHaveCount(1);
    await expect(card.locator('[data-testid^="attribute-value-preview-"]')).toHaveText('Original assigned field');
    await card.locator('[data-testid^="attribute-view-raw-"]').click();
    const content = card.locator('[data-testid^="object-attribute-"]');
    await expect(content).toHaveValue('Original assigned field');
    await expect(content).toHaveAccessibleName(/\S+/);
    const fieldBox = await content.boundingBox();
    const cardBox = await card.boundingBox();
    if (!fieldBox || !cardBox) throw new Error('The field and its object card must be visible');
    expect(fieldBox.width).toBeGreaterThan(cardBox.width * 0.9);
    const value = 'Cục Quản lý xuất nhập cảnh\nGiá trị có dấu tiếng Việt\nDòng nội dung thứ ba\nNội dung được lưu đầy đủ\n'
        + '<h3>Thông tin giấy tờ</h3>\n<table><tr><th>Mã</th><td>ABC-123</td></tr></table>\n'
        + '<script>window.__unsafeLabel = true</script><img src="/cvat-label-unsafe" onerror="window.__unsafeLabel=true">';
    await content.fill(value);
    await expect.poll(async () => (await content.boundingBox())?.height).toBeGreaterThan(fieldBox.height);
    await card.locator('[data-testid^="attribute-view-rendered-"]').click();
    const preview = card.getByTestId('attribute-html-preview');
    await expect(preview.locator('h3')).toHaveText('Thông tin giấy tờ');
    await expect(preview.locator('td')).toHaveText('ABC-123');
    await expect(preview.locator('script, img, iframe, [onerror]')).toHaveCount(0);
    await card.getByTestId('cvat-table-edit-open').click();
    await expect(page.getByTestId('cvat-table-editor-table-0')).toBeVisible();
    await page.getByTestId('cvat-table-edit-cancel').click();
    await page.getByTestId('document-label-tab').click();
    await page.getByTestId('document-add').click();
    await page.getByTestId('document-key').fill('Thông tin xác nhận?');
    const answer = '<p>Nội dung <strong>đã xác nhận</strong></p><script>window.__unsafeLabel=true</script>';
    await page.getByTestId('document-value').fill(answer);
    await page.getByTestId('document-apply').click();
    await expect(page.getByTestId('document-html-preview').locator('strong')).toHaveText('đã xác nhận');
    await expect(page.getByTestId('document-html-preview').locator('script')).toHaveCount(0);
    await page.getByTestId('document-view-raw').click();
    expect(JSON.parse(await page.getByTestId('document-raw').innerText()).value).toBe(answer);
    await page.getByTestId('document-view-rendered').click();
    const saved = page.waitForResponse(response => new URL(response.url()).pathname.endsWith(`/jobs/${fixture.job}/annotations`)
        && ['PUT', 'PATCH'].includes(response.request().method()));
    await page.locator('.cvat-annotation-header-save-button').click();
    const saving = await saved;
    expect(saving.status(), await saving.text()).toBe(200);
    const reloaded = page.waitForResponse(response => response.request().method() === 'POST'
        && response.url().endsWith(`/jobs/${fixture.job}/objects`));
    await page.reload();
    expect(await (await reloaded).json()).toMatchObject({ migrated: 0, task_categories: expect.any(Array) });
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    await expect(card).toHaveCount(1);
    const cardID = await card.getAttribute('id');
    const clientID = /^cvat-objects-sidebar-state-item-(\d+)$/.exec(cardID || '');
    if (!clientID) throw new Error(`The object card must identify its canvas shape: ${cardID}`);
    await expect(page.locator(`#cvat_canvas_shape_${clientID[1]}`)).toBeVisible();
    await card.locator('[data-testid^="attribute-view-raw-"]').click();
    await expect(content).toHaveValue(value);
    await card.locator('[data-testid^="attribute-view-rendered-"]').click();
    const response = await page.request.get(`${fixture.base_url}/api/jobs/${fixture.job}/annotations`, { headers });
    expect(response.status(), await response.text()).toBe(200);
    const annotations: { shapes: { points: number[]; attributes: { value: string }[] }[]; tags: { attributes: { value: string }[] }[] } = await response.json();
    expect(annotations.shapes.map(shape => shape.points)).toEqual([[5, 5, 30, 30]]);
    expect(annotations.shapes[0].attributes.some(attribute => attribute.value === value)).toBe(true);
    expect(annotations.tags).toHaveLength(1);
    expect(annotations.tags[0].attributes.some(attribute => JSON.parse(attribute.value).value === answer)).toBe(true);
    await expect(page.getByTestId('cvat-frame-confirm')).toBeDisabled();
    const sidebar = page.locator('.cvat-objects-sidebar');
    const sidebarBox = await sidebar.boundingBox();
    if (!sidebarBox) throw new Error('The annotation sidebar must be visible');
    expect(sidebarBox.width).toBe(320);
    await page.screenshot({ path: '/tmp/annotation-sidebar-desktop.png' });
    await page.getByTestId('document-label-tab').click();
    await expect(page.getByTestId('document-label-editor')).toBeVisible();
    await expect(page.getByTestId('document-html-preview').locator('strong')).toHaveText('đã xác nhận');
    await page.getByTestId('document-view-raw').click();
    expect(JSON.parse(await page.getByTestId('document-raw').innerText()).value).toBe(answer);
    await page.getByTestId('document-view-rendered').click();
    await page.screenshot({ path: '/tmp/annotation-sidebar-qa.png' });
    await expect.poll(async () => Math.round((await sidebar.boundingBox())?.width ?? 0)).toBe(Math.round(sidebarBox.width));
    await page.locator('.ant-tabs-tab[data-node-key="objects"]').click();
    for (const width of [1280, 1024]) {
        await page.setViewportSize({ width, height: 1000 });
        await expect(preview).toBeInViewport();
        await expect(sidebar).toBeVisible();
        await expect.poll(async () => {
            const compactSidebar = await sidebar.boundingBox();
            if (!compactSidebar) throw new Error('The annotation sidebar must remain visible at compact widths');
            return compactSidebar.width;
        }).toBeLessThanOrEqual(width / 3);
        expect(await sidebar.evaluate(element => element.scrollWidth > element.clientWidth)).toBe(false);
        await page.screenshot({ path: `/tmp/annotation-sidebar-${width}.png` });
    }
    expect(forbidden).toEqual([]);
    expect(errors).toEqual([]);
    expect(unsafeRequests).toEqual([]);
    expect(await page.evaluate(() => '__unsafeLabel' in window)).toBe(false);
});
