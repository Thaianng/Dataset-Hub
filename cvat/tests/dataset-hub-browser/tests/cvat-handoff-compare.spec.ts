import { test, expect, type Page } from '@playwright/test';

// Fixture: a job frame whose hand-off had four boxes with HTML content, then the annotator changed
// "DATE : 03-05-95" to "03-05-96", moved one box, deleted "HOÁ ĐƠN" and drew "Mới thêm" (one box untouched).
// Build it through the Hub API (upload, COCO prelabel, provision, edit the job) and pass the task and job IDs.

async function canvasText(page: Page, clientID: number): Promise<string> {
    await page.locator(`#cvat-objects-sidebar-state-item-${clientID}`).hover();
    const text = page.locator(`.cvat_canvas_text[data-client-id="${clientID}"]`);
    await expect(text).toBeVisible();
    return text.evaluate((element) => [...element.querySelectorAll('tspan')]
        .filter((span) => !span.querySelector('tspan')).map((span) => span.textContent).join('\n'));
}

test('canvas content is rendered text with a toggle, and the hand-off comparison highlights edits', async ({ page }) => {
    const username = process.env.CVAT_E2E_USERNAME;
    const password = process.env.CVAT_E2E_PASSWORD;
    const job = process.env.CVAT_HANDOFF_JOB;
    const task = process.env.CVAT_HANDOFF_TASK;
    if (!username || !password || !job || !task) throw new Error('Hand-off fixture and credentials are required');
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    expect((await page.request.post('/api/auth/login', { data: { username, password } })).ok()).toBe(true);
    await page.goto(`/tasks/${task}/jobs/${job}`);
    await page.locator('.cvat-objects-sidebar-state-item').first().waitFor({ timeout: 120_000 });

    const ids = await page.locator('[id^=cvat_canvas_shape_]').evaluateAll((elements) => elements
        .map((element) => Number(element.id.split('_').pop())));
    const texts: [number, string][] = [];
    // Hovering draws one object's text at a time, so read them one by one.
    for (const id of ids) texts.push([id, await canvasText(page, id)]);
    const edited = texts.find(([, text]) => text.includes('03-05-96'));
    expect(edited).toBeDefined();
    expect(texts.some(([, text]) => text.includes('<'))).toBe(false);
    expect(edited?.[1]).toContain('TIME : 10:30');

    const toggle = page.locator('.cvat-objects-sidebar-content-text');
    await toggle.click();
    expect(await canvasText(page, edited![0])).not.toContain('03-05-96');
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem('clientSettings') ?? '{}').workspace?.showContentText))
        .toBe(false);
    await toggle.click();
    expect(await canvasText(page, edited![0])).toContain('03-05-96');

    await page.getByTestId('cvat-handoff-open').click();
    const summary = page.getByTestId('cvat-handoff-summary');
    await expect(summary).toContainText('2 sửa');
    await expect(summary).toContainText('1 thêm');
    await expect(summary).toContainText('1 xoá');
    await expect(summary).toContainText('1 giữ nguyên');
    const before = page.getByTestId('cvat-handoff-before');
    const after = page.getByTestId('cvat-handoff-after');
    const kinds = async (pane: typeof before): Promise<string[]> => (await pane.locator('[data-change]')
        .evaluateAll((elements) => elements.map((element) => (element as SVGElement).dataset.kind ?? ''))).sort();
    await expect(page.getByTestId('cvat-handoff-after-image')).toHaveCount(1);
    expect(await kinds(before)).toEqual(['modified', 'modified', 'removed']);
    expect(await kinds(after)).toEqual(['added', 'modified', 'modified']);
    const field = page.getByTestId('handoff-field-content');
    await expect(field.locator('del')).toHaveText('03-05-95');
    await expect(field.locator('ins')).toHaveText('03-05-96');
    const full = await before.locator('svg').getAttribute('viewBox');
    await page.locator('[data-testid="handoff-change"][data-change="1"] .hub-handoff-select').click();
    await expect(before.locator('svg')).not.toHaveAttribute('viewBox', full ?? '');
    expect(await after.locator('svg').getAttribute('viewBox')).toBe(await before.locator('svg').getAttribute('viewBox'));
    await page.getByTestId('cvat-handoff-fit').click();
    await expect(before.locator('svg')).toHaveAttribute('viewBox', full ?? '');
    await page.locator('.cvat-handoff-modal .ant-modal-close').click();
    await expect(summary).toHaveCount(0);
    expect(errors).toEqual([]);
});
