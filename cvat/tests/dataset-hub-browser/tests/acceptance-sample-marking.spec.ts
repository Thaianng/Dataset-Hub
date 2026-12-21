import { test, expect } from '@playwright/test';

const token = process.env.CVAT_ADMIN_TOKEN;
if (!token) throw new Error('CVAT_ADMIN_TOKEN is required');

type Verdict = 'passed' | 'failed' | null;
const items = Array.from({ length: 100 }, (_, index) => ({
    index, job: 100 + Math.floor(index / 2), task_id: 1, frame: index % 2, annotator: 1,
    content_sha256: String(index).padStart(64, 'a'), verdict: null as Verdict, note: '',
}));
const jobs = [...new Set(items.map((item) => item.job))];
const engagement = {
    id: 1, dataset_id: 'sample', dataset_name: 'Sample', partner_id: 1, partner_name: 'Partner', provision: null, closed: false,
    image_stats: { delivered: 0, assigned: 0, accepted: 0, rejected: 0, unlabeled: 0, unattributed: 0 },
    released_version: null, release_error: '', groups: [], members: [], jobs: [], max_active_jobs: 5, max_rejections: 3,
    can_manage_quota: true,
};
const pixel = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64',
);

// Pressing a button used to scroll the page by up to 2,600px, so the click landed beside it and nothing was saved.
test('every sampled image can be marked without the page moving', async ({ browser }) => {
    const context = await browser.newContext({
        viewport: { width: 1920, height: 950 }, extraHTTPHeaders: { Authorization: `Token ${token}` },
    });
    const page = await context.newPage();
    const sample = () => ({
        id: 1, created_at: '2026-12-21T02:42:00Z', jobs, open_jobs: jobs, items, failed: 0,
        passed: items.filter((item) => item.verdict === 'passed').length,
        pending: items.filter((item) => item.verdict === null).length,
    });
    await context.route(/\/v1\/engagements$/, (route) => route.fulfill({
        json: { admin: true, items: [engagement], people: [], datasets: [] },
    }));
    await context.route(/\/v1\/partners$/, (route) => route.fulfill({ json: [] }));
    await context.route(/\/v1\/images\/[^/]+\/thumbnail/, (route) => route.fulfill({ contentType: 'image/png', body: pixel }));
    await context.route(/\/v1\/engagements\/1\/acceptance$/, (route) => route.fulfill({
        json: {
            engagement_id: 1, dataset_id: 'sample', me: 1, superuser: true, can_manage: true, auto_assign: true, mail_ready: false,
            reviewers: [{ id: 1, name: 'Reviewer', role: '', has_email: true, auto_assign: true, open_jobs: 0, open_images: 0, completed_jobs: 0 }],
            candidates: [], people: { 1: 'Annotator' }, unassigned_jobs: 0,
            completed_jobs: 0, returned_jobs: 0, sample: sample(),
            jobs: jobs.map((id) => ({
                id, task_id: 1, images: 10, state: 'new', annotator: 1, validator: null, reviewer: 1, updated: '2026-12-21T02:42:00Z',
            })),
        },
    }));
    await context.route(/\/v1\/engagements\/1\/acceptance\/samples\/1$/, (route) => {
        const body = route.request().postDataJSON() as { item: number; verdict: Verdict };
        items[body.item].verdict = body.verdict;
        return route.fulfill({ json: sample() });
    });

    await page.goto('/admin/partners');
    await page.getByTestId('partner-acceptance-tab').click();
    const cards = page.locator('.acceptance-sample-card');
    await expect(cards).toHaveCount(items.length);
    const scrollTop = () => cards.first().evaluate((card) => card.closest('.dataset-hub-page')!.scrollTop);
    for (let index = 0; index < items.length; index += 7) {
        const button = cards.nth(index).getByRole('button').first();
        await button.evaluate((element) => element.scrollIntoView({ block: 'center' }));
        await expect(button).toBeEnabled();
        const box = (await button.boundingBox())!;
        const before = await scrollTop();
        // Raw mouse input: locator.click() would scroll the button back into view and hide the jump.
        await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
        await page.mouse.down();
        await page.waitForTimeout(60);
        await page.mouse.up();
        await expect(cards.nth(index), `image ${index}`).toHaveAttribute('data-verdict', 'passed');
        expect(Math.abs(await scrollTop() - before), `scroll after image ${index}`).toBeLessThanOrEqual(2);
    }
    await context.close();
});
