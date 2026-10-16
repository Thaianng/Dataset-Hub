import { readFileSync } from 'node:fs';
import { test, expect, type Page } from '@playwright/test';

type Task = 'all' | 'kie' | 'detection' | 'ocr' | 'qa' | 'segmentation' | 'classification';
type Label = { id: number; name: string; attributes: { id: number; name: string }[] };
type Shape = { label_id: number; points: number[]; attributes: { spec_id: number; value: string }[] };
type Annotations = { shapes: Shape[]; tags: Omit<Shape, 'points'>[]; tracks: Shape[] };

async function selectTask(page: Page, task: Task): Promise<void> {
    await page.getByTestId('annotation-task-selector').click();
    await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)')
        .getByTestId(`annotation-task-option-${task}`).click();
    await expect(page.getByTestId('annotation-task-selector').locator('.ant-select-selection-item'))
        .toContainText({ all: 'Tất cả', kie: 'KIE', detection: 'Detection', ocr: 'OCR', qa: 'QA',
            segmentation: 'Segmentation', classification: 'Classification' }[task]);
    await page.locator('#cvat-annotation-task').blur();
}

test('task context isolates tools and views while preserving one shared unsaved job', async ({ page }) => {
    test.skip(!process.env.CVAT_TASK_CONTEXT_FIXTURE, 'Requires an owned mixed-task Hub/CVAT fixture');
    test.setTimeout(180_000);
    page.setDefaultTimeout(15_000);
    const fixture: { base_url: string; annotator_token: string; admin_token: string; job: number; task: number } =
        JSON.parse(readFileSync(process.env.CVAT_TASK_CONTEXT_FIXTURE!, 'utf8'));
    if (!fixture.base_url || !fixture.annotator_token || !Number.isInteger(fixture.job)) throw new Error('Invalid fixture');
    const headers = { Authorization: `Token ${fixture.annotator_token}` };
    await page.context().route(`${new URL(fixture.base_url).origin}/**`, route =>
        route.continue({ headers: { ...route.request().headers(), ...headers } }));
    const errors: string[] = [];
    const forbidden: string[] = [];
    const saves: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('response', response => {
        if (response.status() === 403) forbidden.push(new URL(response.url()).pathname);
    });
    page.on('request', request => {
        if (new URL(request.url()).pathname.endsWith(`/jobs/${fixture.job}/annotations`) &&
            ['PUT', 'PATCH'].includes(request.method())) saves.push(request.method());
    });
    await page.setViewportSize({ width: 1600, height: 1000 });
    const opened = await page.goto(`${fixture.base_url}/tasks/${fixture.task}/jobs/${fixture.job}?frame=0`);
    expect(opened?.status()).toBe(200);
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    const cards = page.locator('.cvat-objects-sidebar-state-item');
    const shapes = page.locator('.cvat_canvas_shape');
    await expect(cards).toHaveCount(6);
    await expect(shapes).toHaveCount(3);
    const response = await page.request.get(`${fixture.base_url}/api/labels?job_id=${fixture.job}`, { headers });
    expect(response.status(), await response.text()).toBe(200);
    const { results: labels }: { results: Label[] } = await response.json();
    const label = (name: string): Label => {
        const result = labels.find(item => item.name === name);
        if (!result || !Number.isInteger(result.id)) throw new Error(`Missing fixture label: ${name}`);
        return result;
    };
    const card = (name: string) => page.locator(`.cvat-objects-sidebar-state-item[data-label-id="${label(name).id}"]`);
    const native = async (): Promise<Annotations> => {
        const result = await page.request.get(`${fixture.base_url}/api/jobs/${fixture.job}/annotations`, { headers });
        expect(result.status(), await result.text()).toBe(200);
        const data: Annotations = await result.json();
        if (!Array.isArray(data.shapes) || !Array.isArray(data.tags) || !Array.isArray(data.tracks)) {
            throw new Error('The native annotation response must contain shapes, tags and tracks');
        }
        return data;
    };
    const before = await native();
    await selectTask(page, 'kie');
    await expect(cards).toHaveCount(2);
    await expect(shapes).toHaveCount(1);
    await expect(page.locator('.cvat-canvas-annotation-frame-tags .ant-tag')).toHaveCount(0);
    await expect(card('Document number')).toHaveCount(1);
    const color = await card('Document number').evaluate(element => getComputedStyle(element).backgroundColor);
    await card('Document number').locator('[data-testid^="attribute-view-raw-"]').click();
    await card('Document number').locator('[data-testid^="object-attribute-"]').fill('KIE edited before switching tasks');

    await selectTask(page, 'detection');
    await expect(cards).toHaveCount(1);
    await expect(shapes).toHaveCount(1);
    await expect(card('Signature')).toBeVisible();
    await page.locator('.ant-tabs-tab[data-node-key="labels"]').click();
    await expect(page.locator('.cvat-objects-sidebar-label-item')).toHaveCount(1);
    await page.locator('.ant-tabs-tab[data-node-key="objects"]').click();
    await page.locator('.cvat-draw-rectangle-control').click();
    const draw = page.locator('.cvat-draw-shape-popover:not(.ant-popover-hidden)');
    await expect(draw).toBeVisible();
    await draw.getByRole('combobox').focus();
    await page.keyboard.press('ArrowDown');
    const choices = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)');
    await expect(choices.locator('.ant-select-item-option')).toHaveCount(1);
    await choices.getByTestId(`label-option-${label('Signature').id}`).click();
    await draw.locator('.cvat-draw-rectangle-shape-button').click();
    await expect(page.locator('#cvat-annotation-task')).toBeDisabled();
    await expect(page.locator('.ant-tabs-tab[data-node-key="document"]')).toHaveClass(/ant-tabs-tab-disabled/);
    await page.keyboard.press('Escape');
    await expect(page.locator('#cvat-annotation-task')).toBeEnabled();
    await expect(cards).toHaveCount(1);
    await page.keyboard.press('n');
    await expect(page.locator('#cvat-annotation-task')).toBeDisabled();
    const image = await page.locator('#cvat_canvas_background').boundingBox();
    if (!image) throw new Error('The native canvas must be ready to draw');
    await page.mouse.click(image.x + image.width * 0.2, image.y + image.height * 0.2);
    await page.mouse.click(image.x + image.width * 0.5, image.y + image.height * 0.4);
    await expect(cards).toHaveCount(2);
    await expect(shapes).toHaveCount(2);
    await expect(page.locator('#cvat-annotation-task')).toBeEnabled();
    await page.locator('.cvat-annotation-header-undo-button').click();
    await expect(cards).toHaveCount(1);
    await page.locator('.cvat-annotation-header-redo-button').click();
    await expect(cards).toHaveCount(2);
    await card('Signature').last().hover();
    await page.keyboard.press('Control+c');

    await selectTask(page, 'ocr');
    await expect(cards).toHaveCount(1);
    await expect(shapes).toHaveCount(0);
    await expect(page.locator('.cvat-canvas-annotation-frame-tags .ant-tag')).toHaveCount(1);
    await page.keyboard.press('Control+v');
    await expect(page.locator('.ant-message-warning')).toBeVisible();
    await expect(page.locator('#cvat-annotation-task')).toBeEnabled();
    await expect(cards).toHaveCount(1);
    await card('OCR').locator('[data-testid^="attribute-view-raw-"]').click();
    await card('OCR').locator('[data-testid^="object-attribute-"]').fill('OCR edited independently');
    await page.locator('.cvat-player-next-button').click();
    await expect(cards).toHaveCount(0);
    await page.keyboard.press('Control+1');
    await page.keyboard.press('n');
    await expect(card('OCR')).toHaveCount(1);
    await expect(shapes).toHaveCount(0);
    await card('OCR').locator('[data-testid^="attribute-view-raw-"]').click();
    await card('OCR').locator('[data-testid^="object-attribute-"]').fill('OCR on the second frame');
    await page.locator('.cvat-player-previous-button').click();
    await expect(cards).toHaveCount(1);
    await expect(card('OCR').locator('[data-testid^="attribute-value-preview-"]')).toHaveText('OCR edited independently');

    await selectTask(page, 'qa');
    await expect(page.getByTestId('document-label-editor')).toBeVisible();
    await page.getByTestId('document-edit').click();
    await page.getByTestId('document-value').fill('QA draft survives a task switch');
    await selectTask(page, 'kie');
    await expect(card('Document number').locator('[data-testid^="attribute-value-preview-"]'))
        .toHaveText('KIE edited before switching tasks');
    expect(await card('Document number').evaluate(element => getComputedStyle(element).backgroundColor)).toBe(color);
    await selectTask(page, 'qa');
    await expect(page.getByTestId('document-value')).toHaveValue('QA draft survives a task switch');
    await page.getByTestId('document-apply').click();

    await selectTask(page, 'segmentation');
    await expect(cards).toHaveCount(1);
    await expect(shapes).toHaveCount(1);
    await expect(card('Region')).toBeVisible();
    await expect(page.locator('.cvat-draw-rectangle-control')).toHaveCount(0);
    await selectTask(page, 'classification');
    await expect(cards).toHaveCount(1);
    await expect(shapes).toHaveCount(0);
    await expect(card('Approved')).toBeVisible();

    await selectTask(page, 'all');
    await expect(cards).toHaveCount(7);
    await expect(shapes).toHaveCount(4);
    expect(saves).toEqual([]);
    expect(await native()).toEqual(before);
    await selectTask(page, 'kie');
    for (const width of [1600, 1024]) {
        await page.setViewportSize({ width, height: 1000 });
        const sidebar = page.locator('.cvat-objects-sidebar');
        expect(await sidebar.evaluate(element => ({ width: element.getBoundingClientRect().width,
            overflow: element.scrollWidth > element.clientWidth }))).toEqual({ width: 320, overflow: false });
        await expect(page.getByTestId('annotation-task-selector')).toBeInViewport();
        await page.screenshot({ path: `/tmp/task-context-${width}.png`, animations: 'disabled' });
    }
    const saved = page.waitForResponse(result => new URL(result.url()).pathname.endsWith(`/jobs/${fixture.job}/annotations`)
        && ['PUT', 'PATCH'].includes(result.request().method()));
    await page.locator('.cvat-annotation-header-save-button').click();
    expect((await saved).status()).toBe(200);
    await expect(page.locator('.cvat-annotation-header-save-button')).not.toHaveClass(/cvat-annotation-disabled-header-button/);
    await page.reload();
    await expect(cards).toHaveCount(7, { timeout: 20_000 });
    const after = await native();
    expect(after.shapes).toHaveLength(4);
    expect(after.tags).toHaveLength(5);
    expect(after.tracks).toEqual([]);
    for (const shape of before.shapes) {
        expect(after.shapes.some(item => item.label_id === shape.label_id &&
            JSON.stringify(item.points) === JSON.stringify(shape.points))).toBe(true);
    }
    expect(after.shapes.find(item => item.label_id === label('Document number').id)?.attributes
        .some(attribute => attribute.value === 'KIE edited before switching tasks')).toBe(true);
    expect(after.tags.find(item => item.label_id === label('OCR').id)?.attributes
        .some(attribute => attribute.value === 'OCR edited independently')).toBe(true);
    expect(after.tags.some(item => item.label_id === label('OCR').id && item.attributes
        .some(attribute => attribute.value === 'OCR on the second frame'))).toBe(true);
    expect(after.tags.find(item => item.label_id === label('QA').id)?.attributes
        .some(attribute => JSON.parse(attribute.value).value === 'QA draft survives a task switch')).toBe(true);
    await selectTask(page, 'detection');
    await expect(cards).toHaveCount(2);
    await selectTask(page, 'qa');
    await expect(page.getByTestId('document-label-editor')).toContainText('QA draft survives a task switch');
    expect(errors).toEqual([]);
    expect(forbidden).toEqual([]);
});

test('KIE-only jobs offer their configured tasks without inventing Detection or OCR labels', async ({ page }) => {
    test.skip(!process.env.CVAT_TASK_CONTEXT_KIE_FIXTURE, 'Requires an owned KIE/QA fixture');
    const fixture: { base_url: string; annotator_token: string; task: number; job: number } =
        JSON.parse(readFileSync(process.env.CVAT_TASK_CONTEXT_KIE_FIXTURE!, 'utf8'));
    if (!fixture.base_url || !fixture.annotator_token || !Number.isInteger(fixture.job)) throw new Error('Invalid fixture');
    await page.context().route(`${new URL(fixture.base_url).origin}/**`, route =>
        route.continue({ headers: { ...route.request().headers(), Authorization: `Token ${fixture.annotator_token}` } }));
    await page.goto(`${fixture.base_url}/tasks/${fixture.task}/jobs/${fixture.job}?frame=0`);
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    await page.getByTestId('annotation-task-selector').click();
    const options = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) [data-testid^="annotation-task-option-"]');
    expect(await options.evaluateAll(elements => elements.map(element => element.getAttribute('data-testid'))))
        .toEqual(['annotation-task-option-all', 'annotation-task-option-kie', 'annotation-task-option-qa']);
    await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)').getByTestId('annotation-task-option-kie').click();
    await expect(page.locator('[data-testid^="object-label-"]')).toHaveCount(2);
    await page.locator('[data-testid^="object-label-"]').first().click();
    await expect(page.locator('#cvat-annotation-task')).toBeDisabled();
    await page.keyboard.press('Escape');
    await expect(page.locator('#cvat-annotation-task')).toBeEnabled();
    await selectTask(page, 'qa');
    await expect(page.getByTestId('document-label-editor')).toBeVisible();
});

test('adding Detection in Hub enables it on an existing KIE job before any Detection labels exist', async ({ page }) => {
    test.skip(!process.env.CVAT_CONFIGURED_TASKS_FIXTURE, 'Requires an owned KIE job with editable Hub metadata');
    test.setTimeout(120_000);
    page.setDefaultTimeout(15_000);
    const fixture: { base_url: string; annotator_token: string; admin_token: string;
        dataset: string; task: number; job: number; project: number } =
        JSON.parse(readFileSync(process.env.CVAT_CONFIGURED_TASKS_FIXTURE!, 'utf8'));
    if (!fixture.dataset || !fixture.annotator_token || !fixture.admin_token || !Number.isInteger(fixture.job)) {
        throw new Error('Invalid configured-task fixture');
    }
    const headers = { Authorization: `Token ${fixture.annotator_token}` };
    const ownerHeaders = { Authorization: `Token ${fixture.admin_token}` };
    await page.context().route(`${new URL(fixture.base_url).origin}/**`, route =>
        route.continue({ headers: { ...route.request().headers(), ...headers } }));
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`${fixture.base_url}/tasks/${fixture.task}/jobs/${fixture.job}?frame=0`);
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    const labelsURL = `${fixture.base_url}/api/labels?job_id=${fixture.job}`;
    const before = await page.request.get(labelsURL, { headers });
    expect(before.status()).toBe(200);
    const beforeLabels: { results: Label[] } = await before.json();
    expect(beforeLabels.results.some(label => label.name === 'Seal')).toBe(false);
    const configured = await page.request.patch(`${fixture.base_url}/api/dataset-hub/v1/datasets/${fixture.dataset}`, {
        headers: ownerHeaders, data: { task_categories: ['key-information-extraction', 'object-detection', 'image-text-to-text'] },
    });
    expect(configured.status(), await configured.text()).toBe(200);
    await page.reload();
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    await selectTask(page, 'detection');
    await expect(page.getByTestId('annotation-task-empty')).toBeVisible();
    await expect(page.getByTestId('annotation-task-configure')).toHaveCount(0);
    await expect(page.locator('.cvat-objects-sidebar-state-item')).toHaveCount(0);
    await expect(page.locator('.cvat-draw-rectangle-control')).toHaveCount(0);
    const after = await page.request.get(labelsURL, { headers });
    expect(after.status()).toBe(200);
    expect(await after.json()).toEqual(beforeLabels);
    await selectTask(page, 'kie');
    await expect(page.locator('[data-testid^="object-label-"]')).toHaveCount(2);
    const kieBefore = await page.request.get(`${fixture.base_url}/api/jobs/${fixture.job}/annotations`, { headers });
    expect(kieBefore.status()).toBe(200);
    const kieAnnotations: Annotations = await kieBefore.json();

    const added = await page.request.patch(`${fixture.base_url}/api/projects/${fixture.project}`, {
        headers: ownerHeaders, data: { labels: [{ name: 'Seal', type: 'rectangle', attributes: [] }] },
    });
    expect(added.status(), await added.text()).toBe(200);
    await page.reload();
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    await selectTask(page, 'detection');
    await expect(page.getByTestId('annotation-task-empty')).toHaveCount(0);
    await page.locator('.cvat-draw-rectangle-control').click();
    await page.locator('.cvat-draw-shape-popover:not(.ant-popover-hidden) .cvat-draw-rectangle-shape-button').click();
    const image = await page.locator('#cvat_canvas_background').boundingBox();
    if (!image) throw new Error('The native image must be ready to draw a Detection box');
    await page.mouse.click(image.x + image.width * 0.2, image.y + image.height * 0.2);
    await page.mouse.click(image.x + image.width * 0.5, image.y + image.height * 0.4);
    await expect(page.locator('.cvat-objects-sidebar-state-item')).toHaveCount(1);
    await selectTask(page, 'kie');
    await expect(page.locator('[data-testid^="object-label-"]')).toHaveCount(2);
    const saved = page.waitForResponse(response => new URL(response.url()).pathname.endsWith(`/jobs/${fixture.job}/annotations`)
        && ['PUT', 'PATCH'].includes(response.request().method()));
    await page.locator('.cvat-annotation-header-save-button').click();
    expect((await saved).status()).toBe(200);
    await expect(page.locator('.cvat-annotation-header-save-button')).not.toHaveClass(/cvat-annotation-disabled-header-button/);
    await page.reload();
    await expect(page.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    await selectTask(page, 'detection');
    await expect(page.locator('.cvat-objects-sidebar-state-item')).toHaveCount(1);
    await expect(page.locator('.cvat_canvas_shape')).toHaveCount(1);
    const final = await page.request.get(`${fixture.base_url}/api/jobs/${fixture.job}/annotations`, { headers });
    expect(final.status()).toBe(200);
    const finalAnnotations: Annotations = await final.json();
    expect(finalAnnotations.tags).toEqual(kieAnnotations.tags);
    expect(finalAnnotations.shapes).toHaveLength(1);
    expect(finalAnnotations.shapes[0].attributes).toEqual([]);
    expect(errors).toEqual([]);
});
