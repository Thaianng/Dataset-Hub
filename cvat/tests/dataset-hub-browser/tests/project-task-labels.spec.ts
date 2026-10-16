import { readFileSync } from 'node:fs';
import { test, expect, type APIRequestContext, type Page } from '@playwright/test';

type Label = { id: number; name: string; type: string; color: string;
    attributes: { id: number; name: string; mutable: boolean; input_type: string; default_value: string }[] };
type Task = 'kie' | 'detection' | 'ocr' | 'qa' | 'segmentation' | 'classification';
type Fixture = { base_url: string; dataset: string; project: number; task: number; job: number;
    admin_token: string; annotator_token: string; second_token: string };

async function nativeLabels(request: APIRequestContext, f: Fixture): Promise<Label[]> {
    const response = await request.get(`${f.base_url}/api/labels?project_id=${f.project}`, {
        headers: { Authorization: `Token ${f.admin_token}` },
    });
    expect(response.status(), await response.text()).toBe(200);
    const result: { results: Label[] } = await response.json();
    if (!Array.isArray(result.results)) throw new Error('The project must return a label list');
    return result.results;
}

async function createLabel(page: Page, task: Task, name: string, key: string | null): Promise<void> {
    await page.getByTestId(`task-label-filter-${task}`).click();
    await page.getByTestId('task-label-add').click();
    if (task === 'ocr' || task === 'qa') {
        await expect(page.getByTestId('cvat-label-name')).toHaveValue(task.toUpperCase());
    } else await page.getByTestId('cvat-label-name').fill(name);
    if (key !== null) await page.getByTestId('task-label-key').fill(key);
    await page.getByTestId('cvat-label-save').click();
    await expect(page.getByTestId('task-label-form')).toHaveCount(0);
}

test('project label creation preserves task meaning and existing KIE identities through native Save', async ({ page, browser }) => {
    test.skip(!process.env.CVAT_PROJECT_LABELS_FIXTURE, 'Requires an owned mixed-task Hub project');
    test.setTimeout(180_000);
    page.setDefaultTimeout(15_000);
    const f: Fixture = JSON.parse(readFileSync(process.env.CVAT_PROJECT_LABELS_FIXTURE!, 'utf8'));
    if (!f.dataset || !Number.isInteger(f.project) || !f.admin_token || !f.annotator_token || !f.second_token) {
        throw new Error('Invalid project label fixture');
    }
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    const headers = { Authorization: `Token ${f.admin_token}` };
    await page.context().route(`${new URL(f.base_url).origin}/**`, route =>
        route.continue({ headers: { ...route.request().headers(), ...headers } }));
    const before = await nativeLabels(page.request, f);
    await page.setViewportSize({ width: 1600, height: 1000 });
    await page.goto(`${f.base_url}/projects/${f.project}`);
    await expect(page.getByTestId('task-labels-editor')).toBeVisible();
    await expect(page.getByTestId('task-label-dataset')).toHaveAttribute('href', `/datasets/${f.dataset}?tab=info`);
    await expect(page.locator('[data-testid^="task-label-row-"]')).toHaveCount(3);
    await page.getByTestId('task-label-search').fill('F06B/');
    await expect(page.locator('[data-testid^="task-label-row-"]')).toHaveCount(2);
    await page.getByTestId('task-label-search').fill('so dinh danh');
    await expect(page.locator('[data-testid^="task-label-row-"]')).toHaveCount(1);
    await page.getByTestId('task-label-search').fill('does-not-exist');
    await expect(page.getByTestId('task-label-reset-search')).toBeVisible();
    await page.getByTestId('task-label-reset-search').click();
    await expect(page.locator('[data-testid^="task-label-row-"]')).toHaveCount(3);
    await page.getByTestId('task-label-sort-name').click();
    const sorted = await page.locator('[data-testid^="task-label-row-"] strong').allTextContents();
    expect(sorted).toEqual([...sorted].sort((first, second) => first.localeCompare(second, 'vi')));
    expect(await nativeLabels(page.request, f)).toEqual(before);
    await page.getByTestId('task-label-search').fill('');
    await createLabel(page, 'detection', 'Seal', null);
    const detection = (await nativeLabels(page.request, f)).find(label => label.name === 'Seal');
    if (!detection) throw new Error('The Detection label was not created');
    expect(detection.type).toBe('rectangle');
    expect(detection.attributes).toEqual([]);
    await page.getByTestId(`task-label-edit-${detection.id}`).click();
    await page.getByTestId('cvat-label-add-attribute').click();
    await page.getByTestId('cvat-attribute-name-0').fill('quality');
    await page.getByTestId('cvat-attribute-type-0').click();
    await page.getByTestId('cvat-attribute-type-text-option').click();
    await page.getByTestId('cvat-attribute-values-0').fill('reviewed');
    await page.getByTestId('cvat-label-save').click();
    await expect(page.getByTestId('task-label-form')).toHaveCount(0);
    const withAttribute = (await nativeLabels(page.request, f)).find(label => label.id === detection.id);
    expect(withAttribute?.attributes).toEqual([expect.objectContaining({ name: 'quality', input_type: 'text', default_value: 'reviewed' })]);
    await page.getByTestId(`task-label-edit-${detection.id}`).click();
    await page.getByTestId('cvat-attribute-name-0').fill('kie_key');
    await page.getByTestId('cvat-label-save').click();
    await expect(page.getByTestId('cvat-label-error')).toBeVisible();
    expect((await nativeLabels(page.request, f)).find(label => label.id === detection.id)).toEqual(withAttribute);
    await page.getByTestId('cvat-attribute-name-0').fill('quality');
    await page.getByTestId('cvat-attribute-delete-0').click();
    await page.locator('#cvat-attribute-delete-confirm').click();
    await expect(page.getByTestId('cvat-attribute-name-0')).toHaveCount(0);
    await page.getByTestId('cvat-label-save').click();
    await expect(page.getByTestId('task-label-form')).toHaveCount(0);
    expect((await nativeLabels(page.request, f)).find(label => label.id === detection.id)?.attributes).toEqual([]);
    await createLabel(page, 'kie', 'Mã hồ sơ', 'metadata.case_id');
    const field = (await nativeLabels(page.request, f)).find(label => label.name === 'Mã hồ sơ');
    if (!field) throw new Error('The new KIE field was not created');
    expect(field.type).toBe('any');
    expect(field.attributes).toEqual(expect.arrayContaining([
        expect.objectContaining({ name: 'kie_key', mutable: false, input_type: 'text', default_value: 'metadata.case_id' }),
        expect.objectContaining({ name: 'content', mutable: true, input_type: 'text' }),
    ]));
    await page.getByTestId(`task-label-edit-${field.id}`).click();
    await expect(page.getByTestId('task-label-key')).toHaveAttribute('readonly', '');
    await page.getByTestId('cvat-label-name').fill('Số hồ sơ');
    await page.getByTestId('cvat-label-save').click();
    await expect(page.getByTestId('task-label-form')).toHaveCount(0);
    const renamed = (await nativeLabels(page.request, f)).find(label => label.id === field.id);
    expect(renamed).toEqual({ ...field, name: 'Số hồ sơ' });
    await page.getByTestId('task-label-search').fill('so ho so');
    await expect(page.getByTestId(`task-label-row-${field.id}`)).toBeVisible();
    await expect(page.locator('[data-testid^="task-label-row-"]')).toHaveCount(1);
    await page.getByTestId('task-label-search').fill('');
    await page.getByTestId('task-label-add').click();
    await page.getByTestId('cvat-label-name').fill('Trường bị trùng');
    await page.getByTestId('task-label-key').fill('metadata.case_id');
    await page.getByTestId('cvat-label-save').click();
    await expect(page.getByTestId('cvat-label-error')).toBeVisible();
    expect((await nativeLabels(page.request, f)).some(label => label.name === 'Trường bị trùng')).toBe(false);
    await expect(page.getByTestId('cvat-label-name')).toHaveValue('Trường bị trùng');
    await page.getByTestId('cvat-label-cancel').click();
    await createLabel(page, 'ocr', 'OCR', null);
    const ocr = (await nativeLabels(page.request, f)).find(label => label.name === 'OCR');
    if (!ocr) throw new Error('The OCR content label was not created');
    expect(ocr.type).toBe('tag');
    expect(ocr.attributes).toEqual([expect.objectContaining({ name: 'content', mutable: true, input_type: 'text' })]);
    await expect(page.getByTestId('task-label-add')).toBeDisabled();
    await page.getByTestId('task-label-filter-qa').click();
    await expect(page.getByTestId('task-label-add')).toBeDisabled();
    await createLabel(page, 'segmentation', 'Document region', null);
    expect((await nativeLabels(page.request, f)).find(label => label.name === 'Document region')?.type).toBe('polygon');
    await createLabel(page, 'classification', 'Valid', null);
    const classification = (await nativeLabels(page.request, f)).find(label => label.name === 'Valid');
    if (!classification) throw new Error('The Classification label was not created');
    expect(classification.type).toBe('tag');
    await page.getByTestId(`task-label-delete-${classification.id}`).click();
    await page.getByTestId('task-label-delete-confirm').click();
    await expect(page.getByTestId(`task-label-row-${classification.id}`)).toHaveCount(0);
    const after = await nativeLabels(page.request, f);
    for (const existing of before) expect(after.find(label => label.id === existing.id)).toEqual(existing);
    await page.getByTestId('task-label-filter-kie').click();
    await expect(page.locator('[data-testid^="task-label-row-"]')).toHaveCount(3);
    await page.reload();
    await expect(page.getByTestId('task-labels-editor')).toBeVisible();

    const viewer = await browser.newContext();
    await viewer.route(`${new URL(f.base_url).origin}/**`, route =>
        route.continue({ headers: { ...route.request().headers(), Authorization: `Token ${f.second_token}` } }));
    const readonlyPage = await viewer.newPage();
    await readonlyPage.goto(`${f.base_url}/projects/${f.project}`);
    await expect(readonlyPage.getByTestId('task-labels-editor')).toBeVisible();
    await expect(readonlyPage.getByTestId('task-label-add')).toBeDisabled();
    await expect(readonlyPage.getByTestId(`task-label-edit-${field.id}`)).toBeDisabled();
    const forbidden = await readonlyPage.request.patch(`${f.base_url}/api/labels/${field.id}`, {
        headers: { Authorization: `Token ${f.second_token}` }, data: { name: 'Unauthorized rename' },
    });
    expect(forbidden.status()).toBe(403);
    await viewer.close();

    const annotator = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
    await annotator.route(`${new URL(f.base_url).origin}/**`, route =>
        route.continue({ headers: { ...route.request().headers(), Authorization: `Token ${f.annotator_token}` } }));
    const job = await annotator.newPage();
    job.on('pageerror', error => errors.push(error.message));
    await job.goto(`${f.base_url}/tasks/${f.task}/jobs/${f.job}?frame=0`);
    await expect(job.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    const choose = async (task: Task): Promise<void> => {
        await job.getByTestId('annotation-task-selector').click();
        await job.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)')
            .getByTestId(`annotation-task-option-${task}`).click();
        await job.locator('#cvat-annotation-task').blur();
    };
    const draw = async (label: Label): Promise<void> => {
        await job.locator('.cvat-draw-rectangle-control').click();
        const popover = job.locator('.cvat-draw-shape-popover:not(.ant-popover-hidden)');
        await popover.getByRole('combobox').focus();
        await job.keyboard.press('ArrowDown');
        await job.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)')
            .getByTestId(`label-option-${label.id}`).click();
        await popover.locator('.cvat-draw-rectangle-shape-button').click();
        const image = await job.locator('#cvat_canvas_background').boundingBox();
        if (!image) throw new Error('The CVAT image must be ready to draw');
        await job.mouse.click(image.x + image.width * 0.2, image.y + image.height * 0.2);
        await job.mouse.click(image.x + image.width * 0.5, image.y + image.height * 0.4);
    };
    await choose('detection');
    await draw(detection);
    await expect(job.locator('.cvat-objects-sidebar-state-item')).toHaveCount(1);
    await choose('kie');
    await draw(field);
    const card = job.locator(`.cvat-objects-sidebar-state-item[data-label-id="${field.id}"]`);
    await card.locator('[data-testid^="attribute-view-raw-"]').click();
    await card.locator('[data-testid^="object-attribute-"]').fill('HS-001');
    await choose('ocr');
    await job.keyboard.press('n');
    const ocrCard = job.locator(`.cvat-objects-sidebar-state-item[data-label-id="${ocr.id}"]`);
    await ocrCard.locator('[data-testid^="attribute-view-raw-"]').click();
    await ocrCard.locator('[data-testid^="object-attribute-"]').fill('Nội dung OCR');
    const saved = job.waitForResponse(response => new URL(response.url()).pathname.endsWith(`/jobs/${f.job}/annotations`)
        && ['PUT', 'PATCH'].includes(response.request().method()));
    await job.locator('.cvat-annotation-header-save-button').click();
    expect((await saved).status()).toBe(200);
    await expect(job.locator('.cvat-annotation-header-save-button')).not.toHaveClass(/cvat-annotation-disabled-header-button/);
    await job.reload();
    await expect(job.locator('#cvat_canvas_background')).toBeVisible({ timeout: 20_000 });
    await choose('kie');
    await expect(card.locator('[data-testid^="attribute-value-preview-"]')).toHaveText('HS-001');
    await choose('ocr');
    await expect(ocrCard.locator('[data-testid^="attribute-value-preview-"]')).toHaveText('Nội dung OCR');
    expect(errors).toEqual([]);
    await annotator.close();
});
