import { readFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { test, expect } from '@playwright/test';

test('visual text undo/redo and cropped table edits persist through native CVAT Save', async ({ page, browserName }) => {
    test.skip(process.env.CVAT_EDITOR_TEST !== '1', 'Creates and removes a disposable native CVAT task');
    test.setTimeout(180_000);
    page.setDefaultTimeout(20_000);
    const fixture = process.env.CVAT_EDITOR_AUTH_FIXTURE;
    if (!fixture) throw new Error('CVAT_EDITOR_AUTH_FIXTURE must identify a local administrator token fixture');
    const authentication: { token: string } = JSON.parse(readFileSync(fixture, 'utf8'));
    if (!authentication.token) throw new Error('The fixture requires an administrator token');
    await page.context().setExtraHTTPHeaders({ Authorization: `Token ${authentication.token}` });
    await page.setViewportSize({ width: 1600, height: 1000 });
    const errors: string[] = [];
    const unsafeRequests: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (entry) => {
        if (entry.url().includes('unsafe-editor-image')) unsafeRequests.push(entry.url());
    });
    const table = '<table><thead><tr><th colspan="2">Bảng kê</th></tr></thead><tbody>' +
        '<tr><td rowspan="2">Nhóm A</td><td><strong>Tổng</strong></td></tr><tr><td>300</td></tr>' +
        Array.from({ length: 24 }, (_, index) => `<tr><td>Dòng ${index + 1}</td><td>${index}</td></tr>`).join('') +
        '</tbody></table>';
    const created = await page.request.post('/api/tasks', { data: {
        name: `visual-editor-${randomUUID()}`, labels: [
            { name: 'Table', type: 'rectangle', attributes: [{ name: 'content', input_type: 'text', mutable: true, default_value: '', values: [] }] },
            { name: 'Paragraph', type: 'rectangle', attributes: [{ name: 'content', input_type: 'text', mutable: true, default_value: '', values: [] }] },
            { name: 'QA', type: 'tag', attributes: [{ name: 'content', input_type: 'text', mutable: true, default_value: '', values: [] }] },
        ],
    } });
    expect(created.status(), await created.text()).toBe(201);
    const task: { id: number } = await created.json();
    try {
        const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAFAAAAA8CAIAAAB+RarbAAAAY0lEQVR4nO3PQRHAIADAMOCNR5yhdS62uy5R0M597viT9XXA2wzXGa4zXGe4znCd4TrDdYbrDNcZrjNcZ7jOcJ3hOsN1husM1xmuM1xnuM5wneE6w3WG6wzXGa4zXGe4znDdA+9tAYGV1vKTAAAAAElFTkSuQmCC', 'base64');
        const uploaded = await page.request.post(`/api/tasks/${task.id}/data`, { multipart: {
            image_quality: '100', 'client_files[0]': { name: 'page.png', mimeType: 'image/png', buffer: png },
            'client_files[1]': { name: 'page2.png', mimeType: 'image/png', buffer: png },
        } });
        expect(uploaded.status(), await uploaded.text()).toBe(202);
        const operation: { rq_id: string } = await uploaded.json();
        await expect.poll(async () => {
            const status = await page.request.get(`/api/requests/${encodeURIComponent(operation.rq_id)}`);
            expect(status.status()).toBe(200);
            const result: { status: string; message: string } = await status.json();
            if (result.status === 'failed') throw new Error(result.message);
            return result.status;
        }, { timeout: 60_000 }).toBe('finished');
        const labelsResponse = await page.request.get(`/api/labels?task_id=${task.id}`);
        expect(labelsResponse.ok()).toBe(true);
        const labels: { id: number; name: string; attributes: { id: number; name: string }[] }[] = (await labelsResponse.json()).results;
        const contentLabel = (name: string): { id: number; attribute: number } => {
            const label = labels.find((entry) => entry.name === name);
            const attribute = label?.attributes.find((entry) => entry.name === 'content');
            if (!label || !attribute) throw new Error(`Missing content attribute for ${name}`);
            return { id: label.id, attribute: attribute.id };
        };
        const tableLabel = contentLabel('Table');
        const textLabel = contentLabel('Paragraph');
        const qaLabel = contentLabel('QA');
        const jobsResponse = await page.request.get(`/api/jobs?task_id=${task.id}`);
        expect(jobsResponse.ok()).toBe(true);
        const job: { id: number } = (await jobsResponse.json()).results[0];
        const shapes = [tableLabel, textLabel].map((label, index) => ({
            type: 'rectangle', frame: 0, label_id: label.id, points: index ? [35, 5, 70, 45] : [5, 5, 30, 40],
            occluded: false, outside: false, z_order: 0, rotation: 0, group: 0, source: 'manual',
            attributes: [{ spec_id: label.attribute, value: index ? 'Văn bản thường' : table }],
        }));
        const seeded = await page.request.put(`/api/jobs/${job.id}/annotations`, { data: { shapes, tracks: [], tags: [{
            frame: 0, label_id: qaLabel.id, group: 0, source: 'manual', attributes: [{ spec_id: qaLabel.attribute,
                value: JSON.stringify({ kind: 'qa', key: 'Tên đơn vị?', value: 'Đơn vị A' }) }],
        }] } });
        expect(seeded.status(), await seeded.text()).toBe(200);
        await page.goto(`/tasks/${task.id}/jobs/${job.id}`);
        await expect(page.locator('#cvat_canvas_content')).toBeVisible();
        if (browserName === 'firefox') {
            await page.locator('.cvat-modal-unsupported-platform-warning').getByRole('button').click();
            await expect(page.locator('.cvat-modal-unsupported-platform-warning')).toHaveCount(0);
        }
        await page.locator('.cvat-objects-sidebar-states-header [aria-label="caret-down"]').click();
        const tablePanel = page.locator(`[data-testid^="object-attribute-panel-"][data-testid$="-${tableLabel.attribute}"]`);
        const tableViewport = tablePanel.locator('.cvat-object-item-value-preview');
        const tableContent = tableViewport.getByTestId('annotation-content-preview');
        expect(await tableViewport.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
        expect(await tableContent.evaluate((element) => element.scrollHeight <= element.clientHeight + 1)).toBe(true);
        await tableViewport.hover();
        const scrollDistance = await tableViewport.evaluate((element) => element.scrollHeight - element.clientHeight);
        await page.mouse.wheel(0, scrollDistance);
        await expect.poll(() => tableViewport.evaluate((element) =>
            element.scrollTop + element.clientHeight >= element.scrollHeight - 1)).toBe(true);
        await expect(tableContent.locator('tbody tr').last()).toBeInViewport();
        await tablePanel.screenshot({ path: '../../../.state/table-scroll-preview.png', animations: 'disabled' });
        const text = page.locator(`[data-testid^="object-attribute-editor-"][data-testid$="-${textLabel.attribute}"]`);
        const undo = page.locator('.cvat-annotation-header-undo-button');
        const redo = page.locator('.cvat-annotation-header-redo-button');
        await text.press('ControlOrMeta+a');
        await text.press('x');
        await undo.click();
        await expect(text).toHaveText('Văn bản thường');
        await redo.click();
        await expect(text).toHaveText('x');
        await text.focus();
        await text.press('ControlOrMeta+z');
        await expect(text).toHaveText('Văn bản thường');
        await text.press('ControlOrMeta+Shift+z');
        await expect(text).toHaveText('x');
        await text.press('ControlOrMeta+End');
        await text.press('y');
        await expect(text).toHaveText('xy');
        await text.press('ControlOrMeta+z');
        await expect(text).toHaveText('x');
        await text.press('ControlOrMeta+z');
        await expect(text).toHaveText('Văn bản thường');
        await text.press('ControlOrMeta+Shift+z');
        await expect(text).toHaveText('x');
        await text.press('ControlOrMeta+Shift+z');
        await expect(text).toHaveText('xy');
        const textPanel = page.locator(`[data-testid^="object-attribute-panel-"][data-testid$="-${textLabel.attribute}"]`);
        await textPanel.locator('[data-testid^="attribute-view-raw-"]').click();
        const rawText = textPanel.locator('textarea[data-testid^="object-attribute-"]');
        await rawText.press('ControlOrMeta+a');
        await rawText.press('r');
        await rawText.press('ControlOrMeta+z');
        await expect(rawText).toHaveValue('xy');
        await rawText.press('ControlOrMeta+y');
        await expect(rawText).toHaveValue('r');
        await undo.click();
        await expect(rawText).toHaveValue('xy');
        await textPanel.locator('[data-testid^="attribute-view-rendered-"]').click();
        await expect(text).toHaveText('xy');
        const multiline = 'Dòng một & <mẫu>\nĐặng Thị Hồng – 42 🚀\n\nDòng bốn';
        await text.fill(multiline);
        const multilineSave = page.waitForResponse((response) => response.url().includes(`/jobs/${job.id}/annotations`) &&
            ['PATCH', 'PUT'].includes(response.request().method()));
        await page.locator('.cvat-annotation-header-save-button').click();
        expect((await multilineSave).ok()).toBe(true);
        await page.reload();
        await expect(page.locator('#cvat_canvas_content')).toBeVisible();
        await page.locator('.cvat-objects-sidebar-states-header [aria-label="caret-down"]').click();
        await expect(text).toHaveText(multiline, { useInnerText: true });
        await text.press('ControlOrMeta+a');
        await text.press('Backspace');
        const emptySave = page.waitForResponse((response) => response.url().includes(`/jobs/${job.id}/annotations`) &&
            ['PATCH', 'PUT'].includes(response.request().method()));
        await page.locator('.cvat-annotation-header-save-button').click();
        expect((await emptySave).ok()).toBe(true);
        const cleared = await page.request.get(`/api/jobs/${job.id}/annotations`);
        expect(cleared.ok()).toBe(true);
        const clearedAnnotations: { shapes: { label_id: number; attributes: { value: string }[] }[] } = await cleared.json();
        expect(clearedAnnotations.shapes.find((shape) => shape.label_id === textLabel.id)?.attributes[0].value).toBe('');
        await expect(page.locator('.cvat-annotation-header-save-button')).toHaveText('Save');
        await text.fill('Lưu bằng bàn phím');
        const shortcutSave = page.waitForResponse((response) => response.url().includes(`/jobs/${job.id}/annotations`) &&
            ['PATCH', 'PUT'].includes(response.request().method()), { timeout: 10_000 });
        await text.press('ControlOrMeta+s');
        expect((await shortcutSave).ok()).toBe(true);
        await textPanel.locator('[data-testid^="attribute-view-raw-"]').click();
        await rawText.fill('Giá trị Raw & <ký hiệu>');
        const rawSave = page.waitForResponse((response) => response.url().includes(`/jobs/${job.id}/annotations`) &&
            ['PATCH', 'PUT'].includes(response.request().method()));
        await rawText.press('ControlOrMeta+s');
        expect((await rawSave).ok()).toBe(true);
        await expect(page.locator('.cvat-annotation-header-save-button')).toHaveText('Save');
        await textPanel.locator('[data-testid^="attribute-view-rendered-"]').click();
        const frame = page.locator('.cvat-player-frame-selector input');
        await frame.fill('1');
        await frame.press('Enter');
        await expect(page.locator('.cvat-player-filename-wrapper')).toContainText('page2.png');
        await expect(text).toHaveCount(0);
        await frame.fill('0');
        await frame.press('Enter');
        await expect(text).toHaveText('Giá trị Raw & <ký hiệu>');
        if (browserName === 'chromium') {
            await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
            await text.focus();
            await page.evaluate(async () => navigator.clipboard.write([new ClipboardItem({
                'text/html': new Blob(['<b onclick="window.__editorUnsafe=true">Dán đậm</b><i>Nghiêng</i><u>Gạch chân</u>' +
                    '<script>window.__editorUnsafe=true</script><img src="/unsafe-editor-image" onerror="window.__editorUnsafe=true">'], { type: 'text/html' }),
            })]));
            await text.press('ControlOrMeta+a');
            await text.press('ControlOrMeta+v');
            await expect(text.locator('b')).toHaveText('Dán đậm');
            await expect(text.locator('i')).toHaveText('Nghiêng');
            await expect(text.locator('u')).toHaveText('Gạch chân');
            await expect(text.locator('img, script, [onclick], [onerror]')).toHaveCount(0);
            expect(await page.evaluate(() => Reflect.get(window, '__editorUnsafe'))).toBeUndefined();
            await page.evaluate(async () => navigator.clipboard.writeText('<b>Chữ thường</b> & 42'));
            await text.press('ControlOrMeta+a');
            await text.press('ControlOrMeta+v');
            await expect(text).toHaveText('<b>Chữ thường</b> & 42');
            await expect(text.locator('b')).toHaveCount(0);
        }
        await text.fill('Văn bản & <ghi chú>');
        await text.press('ControlOrMeta+End');
        await text.pressSequentially(' số 42');
        await expect(text).toHaveText('Văn bản & <ghi chú> số 42');
        await text.press('ControlOrMeta+a');
        const textTools = text.locator('..');
        for (const command of ['bold', 'italic', 'underline']) {
            await textTools.getByTestId(`annotation-format-${command}`).click();
        }
        await expect(text.locator('b, strong')).toHaveCount(1);
        await expect(text.locator('i, em')).toHaveCount(1);
        await expect(text.locator('u')).toHaveCount(1);
        await textTools.getByTestId('annotation-format-bold').focus();
        await page.keyboard.press('Enter');
        await expect(text.locator('b, strong')).toHaveCount(0);
        await textTools.getByTestId('annotation-format-bold').focus();
        await page.keyboard.press('Enter');
        await expect(text.locator('b, strong')).toHaveCount(1);
        await text.press('ControlOrMeta+z');
        await expect(text.locator('b, strong')).toHaveCount(0);
        await text.press('ControlOrMeta+Shift+z');
        await expect(text.locator('b, strong')).toHaveCount(1);

        await page.getByTestId('cvat-table-edit-open').click();
        const reference = page.getByTestId('table-reference-image');
        await expect(reference).toBeVisible();
        await expect.poll(() => reference.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
        const croppedWidth = await reference.evaluate((image: HTMLImageElement) => image.naturalWidth);
        await page.getByTestId('table-reference-whole').click();
        await expect.poll(() => reference.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(croppedWidth);
        const cell = page.getByTestId('cvat-table-editor-cell-1');
        await cell.fill('100 & <ghi chú>');
        await cell.press('ControlOrMeta+s');
        await expect(cell.locator('..').locator('.ant-alert-error')).toBeVisible();
        await page.getByTestId('cvat-table-edit-apply').click();
        await page.getByTestId('cvat-table-edit-open').click();
        await expect(cell).toHaveText('100 & <ghi chú>');
        await cell.fill('Nhóm B & <ghi chú>');
        await cell.press('ControlOrMeta+a');
        const dialog = page.locator('.cvat-table-editor');
        for (const command of ['bold', 'italic', 'underline']) {
            await dialog.getByTestId(`annotation-format-${command}`).click();
        }
        await expect(cell.locator('b, strong')).toHaveCount(1);
        await expect(cell.locator('i, em')).toHaveCount(1);
        await expect(cell.locator('u')).toHaveCount(1);
        await page.getByTestId('cvat-table-editor-cell-0').click();
        await page.getByTestId('table-split').click();
        await expect(page.getByTestId('cvat-table-editor-table-0').locator('th')).toHaveCount(2);
        await page.getByTestId('table-undo').click();
        await expect(cell.locator('u')).toHaveCount(1);
        await page.screenshot({ path: '../../../.state/visual-editor-table.png', animations: 'disabled' });
        await page.setViewportSize({ width: 700, height: 900 });
        const bounds = await dialog.boundingBox();
        if (!bounds) throw new Error('Table editor must remain visible on a narrow viewport');
        expect(bounds.x).toBeGreaterThanOrEqual(0);
        expect(bounds.x + bounds.width).toBeLessThanOrEqual(700);
        await page.screenshot({ path: '../../../.state/visual-editor-table-narrow.png', animations: 'disabled' });
        await page.getByTestId('cvat-table-edit-apply').click();
        await page.setViewportSize({ width: 1600, height: 1000 });
        await page.getByTestId('document-label-tab').click();
        await page.getByTestId('document-edit').click();
        const answer = page.getByTestId('document-value');
        await answer.fill('Đơn vị B');
        await answer.press('ControlOrMeta+s');
        await expect(answer.locator('..').locator('.ant-alert-error')).toBeVisible();
        await answer.press('ControlOrMeta+a');
        await answer.press('ControlOrMeta+b');
        await expect(answer.locator('b, strong')).toHaveCount(1);
        await page.getByTestId('document-apply').click();
        await undo.click();
        await expect(page.locator('.cvat-document-value')).toHaveText('Đơn vị A');
        await redo.click();
        await expect(page.getByTestId('document-html-preview')).toContainText('Đơn vị B');
        const saving = page.waitForResponse((response) => response.url().includes(`/jobs/${job.id}/annotations`) &&
            ['PATCH', 'PUT'].includes(response.request().method()));
        await page.locator('.cvat-annotation-header-save-button').click();
        expect((await saving).ok()).toBe(true);
        const saved = await page.request.get(`/api/jobs/${job.id}/annotations`);
        expect(saved.ok()).toBe(true);
        const annotations: { shapes: { label_id: number; attributes: { value: string }[] }[];
            tags: { attributes: { value: string }[] }[] } = await saved.json();
        const tableHtml = annotations.shapes.find((shape) => shape.label_id === tableLabel.id)?.attributes[0].value;
        if (!tableHtml) throw new Error('Saved table content is missing');
        expect(tableHtml).toContain('rowspan="2"');
        expect(tableHtml).toContain('colspan="2"');
        expect(tableHtml).toContain('<strong>Tổng</strong>');
        expect(tableHtml).toContain('<u>');
        expect(tableHtml).toContain('&lt;ghi chú&gt;');
        expect(annotations.shapes.find((shape) => shape.label_id === textLabel.id)?.attributes[0].value).toContain('<u>');
        expect(JSON.parse(annotations.tags[0].attributes[0].value).value).toMatch(/<(b|strong)>/);
        await page.reload();
        await expect(page.locator('#cvat_canvas_content')).toBeVisible();
        await page.locator('.cvat-objects-sidebar-states-header [aria-label="caret-down"]').click();
        await expect(text.locator('u')).toHaveCount(1);
        await expect(text).toHaveText('Văn bản & <ghi chú> số 42');
        await page.screenshot({ path: '../../../.state/visual-editor-text.png', animations: 'disabled' });
        await tablePanel.locator('[data-testid^="attribute-view-raw-"]').click();
        await tablePanel.locator('textarea[data-testid^="object-attribute-"]').fill('');
        await tablePanel.locator('[data-testid^="attribute-view-rendered-"]').click();
        await tablePanel.getByTestId('cvat-table-edit-open').click();
        await expect(page.getByTestId('cvat-table-editor-table-0').locator('td')).toHaveCount(4);
        await page.getByTestId('cvat-table-editor-cell-0').fill('Bỏ thay đổi này');
        await page.getByTestId('cvat-table-edit-cancel').click();
        await expect(page.locator('.cvat-table-editor')).toHaveCount(0);
        await tablePanel.getByTestId('cvat-table-edit-open').click();
        await expect(page.getByTestId('cvat-table-editor-cell-0')).toBeEmpty();
        await page.getByTestId('cvat-table-editor-cell-0').fill('Bảng mới');
        await page.getByTestId('cvat-table-edit-apply').click();
        const saveNewTable = page.waitForResponse((response) => response.url().includes(`/jobs/${job.id}/annotations`) &&
            ['PATCH', 'PUT'].includes(response.request().method()));
        await page.locator('.cvat-annotation-header-save-button').click();
        expect((await saveNewTable).ok()).toBe(true);
        await page.reload();
        await expect(page.locator('#cvat_canvas_content')).toBeVisible();
        await page.locator('.cvat-objects-sidebar-states-header [aria-label="caret-down"]').click();
        const newTable = tablePanel.getByTestId('attribute-html-preview').locator('table');
        await expect(newTable.locator('td')).toHaveCount(4);
        await expect(newTable.locator('td').first()).toHaveText('Bảng mới');
        expect(errors).toEqual([]);
        expect(unsafeRequests).toEqual([]);
    } finally {
        const removed = await page.request.delete(`/api/tasks/${task.id}`);
        expect(removed.status(), await removed.text()).toBe(204);
    }
});
