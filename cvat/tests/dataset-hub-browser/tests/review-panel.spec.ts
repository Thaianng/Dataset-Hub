import { readFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { test, expect } from '@playwright/test';

test('review panel stays open across frame navigation until explicitly closed', async ({ page }) => {
    test.skip(process.env.CVAT_REVIEW_PANEL_TEST !== '1', 'Creates and removes a disposable two-frame CVAT task');
    test.setTimeout(120_000);
    page.setDefaultTimeout(20_000);
    const fixture = process.env.CVAT_REVIEW_AUTH_FIXTURE;
    if (!fixture) throw new Error('CVAT_REVIEW_AUTH_FIXTURE must identify a local administrator token fixture');
    const authentication: { token: string } = JSON.parse(readFileSync(fixture, 'utf8'));
    if (!authentication.token) throw new Error('The fixture requires an administrator token');
    await page.context().setExtraHTTPHeaders({ Authorization: `Token ${authentication.token}` });
    await page.setViewportSize({ width: 1600, height: 1000 });
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const created = await page.request.post('/api/tasks', { data: {
        name: `review-panel-${randomUUID()}`, labels: [{ name: 'Document', type: 'rectangle' }],
    } });
    expect(created.status(), await created.text()).toBe(201);
    const task: { id: number } = await created.json();
    try {
        const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAFAAAAA8CAIAAAB+RarbAAAAY0lEQVR4nO3PQRHAIADAMOCNR5yhdS62uy5R0M597viT9XXA2wzXGa4zXGe4znCd4TrDdYbrDNcZrjNcZ7jOcJ3hOsN1husM1xmuM1xnuM5wneE6w3WG6wzXGa4zXGe4znDdA+9tAYGV1vKTAAAAAElFTkSuQmCC', 'base64');
        const uploaded = await page.request.post(`/api/tasks/${task.id}/data`, { multipart: {
            image_quality: '100',
            'client_files[0]': { name: 'page-0.png', mimeType: 'image/png', buffer: png },
            'client_files[1]': { name: 'page-1.png', mimeType: 'image/png', buffer: png },
        } });
        expect(uploaded.status(), await uploaded.text()).toBe(202);
        const operation: { rq_id: string } = await uploaded.json();
        await expect.poll(async () => {
            const response = await page.request.get(`/api/requests/${encodeURIComponent(operation.rq_id)}`);
            expect(response.status()).toBe(200);
            const result: { status: string; message: string } = await response.json();
            if (result.status === 'failed') throw new Error(result.message);
            return result.status;
        }, { timeout: 60_000 }).toBe('finished');
        const jobsResponse = await page.request.get(`/api/jobs?task_id=${task.id}`);
        expect(jobsResponse.ok()).toBe(true);
        const job: { id: number } = (await jobsResponse.json()).results[0];
        await page.goto(`/tasks/${task.id}/jobs/${job.id}`);
        await expect(page.locator('#cvat_canvas_content')).toBeVisible();
        const toggle = page.getByTestId('cvat-review-menu');
        const panel = page.getByTestId('cvat-review-panel');
        const frame = page.locator('.cvat-player-frame-selector input');
        await expect(toggle).toHaveAttribute('aria-expanded', 'false');
        await toggle.click();
        await expect(panel).toBeVisible();
        await frame.fill('1');
        await frame.press('Enter');
        await expect(frame).toHaveValue('1');
        await expect(page.locator('.cvat-player-filename-wrapper')).toContainText('page-1.png');
        await expect(panel).toBeVisible();
        await frame.fill('0');
        await frame.press('Enter');
        await expect(page.locator('.cvat-player-filename-wrapper')).toContainText('page-0.png');
        await expect(panel).toBeVisible();
        const save = page.locator('.cvat-annotation-header-save-button');
        await save.click();
        await expect(save).toHaveText('Save');
        await expect(panel).toBeVisible();
        await page.getByTestId('job-submit-review').click();
        await page.locator('#job-review-confirm').click();
        await expect(page.getByTestId('job-approve')).toBeVisible();
        await expect(panel).toBeVisible();
        await page.getByTestId('job-approve').click();
        await page.locator('#job-review-confirm').click();
        await expect(page.getByTestId('job-approve')).toHaveCount(0);
        await expect(panel).toBeVisible();
        await page.getByTestId('job-request-changes').click();
        await page.locator('#job-review-confirm').click();
        await expect(page.getByTestId('job-submit-review')).toBeVisible();
        await expect(panel).toBeVisible();
        await page.screenshot({ path: '../../../.state/review-panel-open.png', animations: 'disabled' });
        await page.getByTestId('cvat-review-close').click();
        await expect(panel).toBeHidden();
        await expect(toggle).toBeFocused();
        await expect(toggle).toHaveAttribute('aria-expanded', 'false');
        await toggle.click();
        await expect(panel).toBeVisible();
        await toggle.click();
        await expect(panel).toBeHidden();
        await frame.fill('1');
        await frame.press('Enter');
        await expect(page.locator('.cvat-player-filename-wrapper')).toContainText('page-1.png');
        await expect(panel).toBeHidden();
        expect(errors).toEqual([]);
    } finally {
        const deleted = await page.request.delete(`/api/tasks/${task.id}`);
        expect(deleted.status(), await deleted.text()).toBe(204);
    }
});
