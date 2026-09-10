import { test, expect } from '@playwright/test';

type Shape = { id?: number; frame: number; label_id: number; type: string; points: number[]; attributes: { spec_id: number; value: string }[] };
type AnnotationData = { shapes: Shape[]; tracks: object[]; tags: object[] };
function geometry(shapes: Shape[]): string[] {
    return shapes.map((shape) => JSON.stringify([shape.label_id, shape.type, shape.points, shape.attributes])).sort();
}

test('history selection is local, current restores the image, and Save preserves other frames', async ({ page }) => {
    const username = process.env.CVAT_E2E_USERNAME;
    const password = process.env.CVAT_E2E_PASSWORD;
    const job = process.env.CVAT_HISTORY_JOB;
    const task = process.env.CVAT_HISTORY_TASK;
    const revision = process.env.CVAT_HISTORY_REVISION;
    if (!username || !password || !job || !task || !revision) throw new Error('History integration fixture and credentials are required');
    const errors: string[] = [];
    const writes: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto('/auth/login?next=/datasets');
    await page.locator('#credential').fill(username);
    await page.locator('#password').fill(password);
    await page.locator('button[type="submit"]').click();
    await expect(page).toHaveURL((url) => url.pathname === '/datasets');
    const originalResponse = await page.request.get(`/api/jobs/${job}/annotations`);
    expect(originalResponse.ok()).toBe(true);
    const original: AnnotationData = await originalResponse.json();
    await page.goto(`/tasks/${task}/jobs/${job}`);
    page.on('request', (request) => {
        if (request.url().includes('/annotations') && ['PUT', 'PATCH', 'DELETE'].includes(request.method())) writes.push(request.url());
    });
    const open = page.getByTestId('cvat-image-history-open');
    await open.click();
    await expect(open).toHaveCSS('height', '24px');
    const loaded = page.waitForResponse((response) => response.url().includes('/history-shapes'));
    await page.getByTestId(`cvat-history-revision-${revision}`).click();
    const response = await loaded;
    expect(response.ok()).toBe(true);
    const snapshot: { frame: number; shapes: Shape[] } = await response.json();
    await expect(page.getByTestId('cvat-history-loading')).toHaveCount(0);
    await expect(open).toContainText('chưa Save');
    expect(writes).toEqual([]);
    await open.click();
    await page.getByTestId('cvat-history-current').click();
    await expect(open).not.toContainText('chưa Save');
    expect(writes).toEqual([]);
    await page.keyboard.press('Control+s');
    await expect(open).not.toContainText('chưa Save');
    await expect(open).toBeEnabled();
    const restoredResponse = await page.request.get(`/api/jobs/${job}/annotations`);
    expect(restoredResponse.ok()).toBe(true);
    const restored: AnnotationData = await restoredResponse.json();
    expect(restored.shapes.map((shape) => JSON.stringify(shape)).sort())
        .toEqual(original.shapes.map((shape) => JSON.stringify(shape)).sort());
    await open.click();
    await page.getByTestId(`cvat-history-revision-${revision}`).click();
    await expect(page.getByTestId('cvat-history-loading')).toHaveCount(0);
    await expect(open).toContainText('chưa Save');
    // Only save an equivalent revision on this existing integration fixture.
    expect(geometry(snapshot.shapes)).toEqual(geometry(original.shapes.filter((shape) => shape.frame === snapshot.frame)));
    await page.keyboard.press('Control+s');
    await expect(open).not.toContainText('chưa Save');
    const savedResponse = await page.request.get(`/api/jobs/${job}/annotations`);
    expect(savedResponse.ok()).toBe(true);
    const saved: AnnotationData = await savedResponse.json();
    expect(geometry(saved.shapes.filter((shape) => shape.frame === snapshot.frame))).toEqual(geometry(snapshot.shapes));
    const byId = (left: Shape, right: Shape): number => {
        if (left.id === undefined || right.id === undefined) throw new Error('Saved shapes must have server IDs');
        return left.id - right.id;
    };
    expect(saved.shapes.filter((shape) => shape.frame !== snapshot.frame).sort(byId))
        .toEqual(original.shapes.filter((shape) => shape.frame !== snapshot.frame).sort(byId));
    expect(saved.tags).toEqual(original.tags);
    expect(saved.tracks).toEqual(original.tracks);
    expect(errors).toEqual([]);
    await open.click();
    await page.screenshot({ path: '/tmp/cvat-history-dropdown.png' });
});
