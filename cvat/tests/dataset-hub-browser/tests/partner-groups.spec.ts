import { readFileSync } from 'node:fs';
import { randomBytes, randomUUID } from 'node:crypto';
import { test, expect } from '@playwright/test';

test('partner groups and redistribution preserve accepted frames and actual native media', async ({ browser }) => {
    const fixturePath = process.env.CVAT_PARTNER_GROUPS_FIXTURE;
    test.skip(!fixturePath, 'Requires disposable Hub/CVAT databases and real S3 images');
    const fixture: { tokens: { reviewer: string }; reviewer: number; annotator: number; job: number; engagement: number; task: number } =
        JSON.parse(readFileSync(fixturePath!, 'utf8'));
    const baseURL = process.env.CVAT_BROWSER_URL;
    if (!baseURL || new URL(baseURL).hostname !== '127.0.0.1') throw new Error('Use the isolated local partner preview');
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const headers = { Authorization: `Token ${fixture.tokens.reviewer}` };
    await context.route(`${new URL(baseURL).origin}/**`, (route) => route.continue({
        headers: { ...route.request().headers(), ...headers },
    }));
    const page = await context.newPage();
    page.setDefaultTimeout(15_000);
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    try {
        const teamResponse = await page.request.get('/api/dataset-hub/v1/partner-portal/team', { headers });
        expect(teamResponse.ok()).toBe(true);
        const team: { members: { id: number; name: string }[] } = await teamResponse.json();
        const existingReviewer = team.members.find((member) => member.id === fixture.reviewer)!;
        const originalAnnotator = team.members.find((member) => member.id === fixture.annotator)!;
        const added = [];
        for (const reviewer of [true, false]) {
            const name = `group-${randomUUID()}`;
            const created = await page.request.post('/api/dataset-hub/v1/partner-portal/team', { headers, data: {
                display_name: name, username: name, password: `${randomBytes(32).toString('base64url')}aA!9`, email: '', reviewer,
            } });
            expect(created.ok(), await created.text()).toBe(true);
            const response: { members: { id: number; name: string }[] } = await created.json();
            added.push(response.members.find((member) => member.name === name)!);
        }
        await page.goto('/partner');
        await page.getByTestId('partner-groups-tab').click();
        await page.getByTestId('partner-group-create').click();
        await page.getByTestId('partner-group-name').fill('Nhóm tài liệu');
        for (const reviewer of [existingReviewer, added[0]]) {
            const select = page.getByTestId('partner-group-reviewers').locator('input');
            await select.click(); await select.fill(reviewer.name); await select.press('Enter');
        }
        await page.keyboard.press('Escape');
        for (const annotator of [originalAnnotator, added[1]]) {
            const select = page.getByTestId('partner-group-annotators').locator('input');
            await select.click(); await select.fill(annotator.name); await select.press('Enter');
        }
        await page.keyboard.press('Escape');
        const saving = page.waitForResponse((response) => response.url().endsWith('/partner-portal/groups') &&
            response.request().method() === 'POST');
        await page.getByTestId('partner-group-save').click();
        const saved = await saving; expect(saved.ok()).toBe(true);
        const groups: { items: { id: number; reviewer_ids: number[]; annotator_ids: number[] }[] } = await saved.json();
        expect(groups.items[0].reviewer_ids).toHaveLength(2);
        expect(groups.items[0].annotator_ids).toHaveLength(2);
        await expect(page.getByTestId(`partner-group-${groups.items[0].id}`)).toBeVisible();
        await page.screenshot({ path: '../../../.state/partner-groups-browser/groups-desktop.png', animations: 'disabled' });
        await page.getByTestId('partner-work-tab').click();
        const datasets = page.getByTestId('partner-engagement-select').locator('input');
        await datasets.fill(`#${fixture.engagement}`);
        await datasets.press('Enter');
        await page.getByTestId(`engagement-job-select-${fixture.job}`).check();
        await page.getByTestId('engagement-bind-group').click();
        await page.keyboard.press('Enter');
        const binding = page.waitForResponse((response) => response.url().endsWith(`/engagements/${fixture.engagement}/groups`));
        await page.getByTestId('engagement-bind-submit').click();
        expect((await binding).ok()).toBe(true);
        await page.getByTestId('engagement-redistribute').click();
        await page.getByTestId('redistribution-sources').click();
        await page.keyboard.press('Enter');
        const target = page.getByTestId('redistribution-targets').locator('input');
        await target.click(); await target.fill(added[1].name); await target.press('Enter'); await page.keyboard.press('Escape');
        await page.getByTestId('redistribution-size').fill('1');
        const previewing = page.waitForResponse((response) => response.url().endsWith('/redistribution/preview'));
        await page.getByTestId('redistribution-preview').click();
        const preview = await previewing; expect(preview.ok()).toBe(true);
        const plan: { images: number; protected_images: number; allocations: object[]; conflicts: string[] } = await preview.json();
        expect([plan.images, plan.protected_images, plan.allocations.length]).toEqual([2, 2, 2]);
        expect(plan.conflicts).toEqual([]);
        await expect(page.getByTestId('redistribution-summary')).toHaveCSS('display','grid');
        await page.screenshot({ path: '../../../.state/partner-groups-browser/allocation-desktop.png', animations: 'disabled' });
        await page.setViewportSize({ width: 390, height: 844 });
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.screenshot({ path: '../../../.state/partner-groups-browser/allocation-mobile.png', animations: 'disabled' });
        const executing = page.waitForResponse((response) => response.url().endsWith('/redistribution'));
        await page.getByTestId('redistribution-confirm').click();
        const executed = await executing; expect(executed.ok()).toBe(true);
        const result: { jobs: { job_id: number; task_id: number }[] } = await executed.json();
        await expect(page.getByTestId('redistribution-done')).toBeVisible();
        for (const job of result.jobs) {
            expect(job.task_id).toBe(fixture.task);
            const read = await page.request.get(`/api/jobs/${job.job_id}`, { headers });
            expect(read.ok()).toBe(true);
            const native: { included_frames: number[] } = await read.json();
            expect(native.included_frames).toHaveLength(1);
            const image = await page.request.get(`/api/jobs/${job.job_id}/data?type=frame&number=${native.included_frames[0]}&quality=compressed`, { headers });
            expect(image.ok()).toBe(true);
            expect((await image.body()).length).toBeGreaterThan(100);
        }
        const source = await page.request.get(`/api/jobs/${fixture.job}`, { headers });
        expect((await source.json()).included_frames).toEqual([1, 3]);
        await page.getByTestId('redistribution-done').click();
        const job = result.jobs[0];
        const mobileLink = page.getByTestId(`engagement-job-link-${job.job_id}`);
        await expect(mobileLink).toHaveAttribute('href', `/tasks/${job.task_id}/jobs/${job.job_id}`);
        const bounds = await mobileLink.boundingBox();
        expect(bounds && bounds.x >= 0 && bounds.x + bounds.width <= 390).toBe(true);
        await page.getByTestId('engagement-quota-tab').click();
        await page.locator(`#partner-person-quota-${fixture.annotator}_jobs`).fill('4');
        const savingQuota = page.waitForResponse((response) => response.url().endsWith(`/engagements/${fixture.engagement}/quota`) &&
            response.request().method() === 'PUT');
        await page.getByTestId(`person-quota-${fixture.annotator}`).click();
        expect((await savingQuota).ok()).toBe(true);
        expect(errors).toEqual([]);
    } finally { await context.close(); }
});
