import { readFileSync } from 'node:fs';
import { test, expect, Request } from '@playwright/test';

test('job thumbnails are bounded and parallel, and opening/navigating preserves annotations', async ({ page }) => {
    test.skip(process.env.CVAT_JOB_LOADING_TEST !== '1', 'Requires a readable multi-frame job on the local server');
    test.setTimeout(120_000);
    const path = process.env.CVAT_JOB_LOADING_FIXTURE;
    if (!path) throw new Error('CVAT_JOB_LOADING_FIXTURE must identify a local token and multi-frame job');
    const fixture: { token: string; task_id: number; job_id: number } = JSON.parse(readFileSync(path, 'utf8'));
    if (!fixture.token || !Number.isInteger(fixture.task_id) || !Number.isInteger(fixture.job_id)) {
        throw new Error('A token, task_id and job_id are required');
    }
    await page.context().setExtraHTTPHeaders({ Authorization: `Token ${fixture.token}` });
    await page.setViewportSize({ width: 1600, height: 1000 });
    const session = await page.context().newCDPSession(page);
    await session.send('Network.enable');
    await session.send('Network.emulateNetworkConditions', {
        offline: false, latency: 80, downloadThroughput: -1, uploadThroughput: -1,
    });
    const pending = new Set<Request>();
    let maxPreviews = 0;
    const intervals = new Map<string, { start: number; end: number }>();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (request) => {
        const pathname = new URL(request.url()).pathname;
        if (/\/api\/jobs\/\d+\/preview$/.test(pathname)) {
            pending.add(request);
            maxPreviews = Math.max(maxPreviews, pending.size);
        }
        if (pathname === `/api/jobs/${fixture.job_id}` || pathname === '/api/labels') {
            intervals.set(pathname, { start: performance.now(), end: Infinity });
        }
    });
    page.on('requestfinished', (request) => {
        pending.delete(request);
        const interval = intervals.get(new URL(request.url()).pathname);
        if (interval) interval.end = performance.now();
    });
    page.on('requestfailed', (request) => pending.delete(request));
    const original = await page.request.get(`/api/jobs/${fixture.job_id}/annotations`);
    expect(original.status(), await original.text()).toBe(200);
    const annotations = await original.json();
    await page.goto('/jobs');
    await expect(page.locator('img.cvat-jobs-page-job-item-card-preview').nth(3)).toBeVisible();
    expect(maxPreviews).toBeGreaterThan(1);
    expect(maxPreviews).toBeLessThanOrEqual(4);
    await page.getByTestId(`job-card-${fixture.job_id}`).locator('img').click();
    await expect(page.locator('#cvat_canvas_content')).toBeVisible();
    await expect(page.locator('.cvat-spinner-container')).toBeHidden();
    const job = intervals.get(`/api/jobs/${fixture.job_id}`);
    const labels = intervals.get('/api/labels');
    expect(job).toBeDefined();
    expect(labels).toBeDefined();
    expect(labels!.start).toBeLessThan(job!.end);
    for (const frame of [1, 0]) {
        const rendered = page.evaluate(() => new Promise<void>((resolve) => {
            document.querySelector('#cvat_canvas_wrapper')!.addEventListener('canvas.setup', () => resolve(), { once: true });
        }));
        const input = page.locator('.cvat-player-frame-selector input');
        await input.fill(String(frame));
        await input.press('Enter');
        await rendered;
        await expect(input).toHaveValue(String(frame));
        await expect(page.locator('.cvat-spinner-container')).toBeHidden();
    }
    const saved = await page.request.get(`/api/jobs/${fixture.job_id}/annotations`);
    expect(saved.status(), await saved.text()).toBe(200);
    expect(await saved.json()).toEqual(annotations);
    expect(errors).toEqual([]);
});
