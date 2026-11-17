import { readFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { test, expect, type BrowserContext } from '@playwright/test';

async function authorizeLocalRequests(context: BrowserContext, baseURL: string, token: string): Promise<Record<string, string>> {
    const headers = { Authorization: `Token ${token}` };
    await context.route(`${new URL(baseURL).origin}/**`, (route) => route.continue({
        headers: { ...route.request().headers(), ...headers },
    }));
    return headers;
}

test('working surfaces keep controls, nested scrolling and mobile layouts usable with reduced motion', async ({ browser }) => {
    const path = process.env.CVAT_WORKSPACE_CRAFT_FIXTURE;
    test.skip(!path, 'Requires isolated Hub/CVAT data and partner accounts');
    test.setTimeout(360_000);
    const fixture: { tokens: { admin: string; reviewer: string }; dataset: string; task: number; job: number;
        engagement: number } =
        JSON.parse(readFileSync(path!, 'utf8'));
    const baseURL = process.env.CVAT_BROWSER_URL;
    if (!baseURL) throw new Error('CVAT_BROWSER_URL must identify the isolated preview');
    const errors: string[] = [];
    for (const reducedMotion of ['no-preference', 'reduce'] as const) {
        const context = await browser.newContext({ reducedMotion });
        const headers = await authorizeLocalRequests(context, baseURL, fixture.tokens.admin);
        const page = await context.newPage();
        page.setDefaultTimeout(15_000);
        page.on('pageerror', (error) => errors.push(error.message));
        const prelabelDataset = randomUUID();
        const created = await page.request.post('/api/dataset-hub/v1/datasets', { headers, data: {
            dataset_id: prelabelDataset, slug: `craft-preview-${prelabelDataset}`,
            pretty_name: 'Prelabel layout check', task_categories: ['object-detection'],
        } });
        expect(created.status(), await created.text()).toBe(201);
        try {
            const rounds = await page.request.get('/api/dataset-hub/v1/engagements', { headers });
            expect(rounds.ok(), await rounds.text()).toBe(true);
            const data: { items: { dataset_id: string; released_version: string | null }[] } = await rounds.json();
            const released = data.items.find((item) => item.released_version);
            if (!released) throw new Error('A released dataset is required to inspect version rows');
            const cases = [
                { name: 'catalog', route: '/datasets', anchor: 'catalog-heading' },
                { name: 'create', route: '/datasets/new', anchor: 'dataset-new-name' },
                { name: 'data', route: `/datasets/${fixture.dataset}?tab=viewer`, anchor: 'dataset-content-viewer' },
                { name: 'versions', route: `/datasets/${released.dataset_id}?tab=versions`, anchor: 'dataset-versions' },
                { name: 'information', route: `/datasets/${fixture.dataset}?tab=info`, anchor: 'dataset-content-info' },
                { name: 'training', route: '/training?tab=setup', anchor: 'training-setup-form' },
                { name: 'script', route: '/training?tab=scripts', anchor: 'training-script-form' },
                { name: 'infer', route: '/infer?view=playground&endpoint=', anchor: 'infer-page' },
                { name: 'accounts', route: '/admin/users', anchor: 'AdminUsersPage' },
                { name: 'trash', route: '/datasets/trash', anchor: 'TrashPage' },
                { name: 'guide', route: '/docs/guide', anchor: 'guide-page' },
                { name: 'dictionary', route: '/docs/data-dictionary', anchor: 'data-dictionary-page' },
            ];
            for (const item of cases) {
                await page.setViewportSize({ width: 1440, height: 900 });
                await page.goto(item.route);
                await expect(page.getByTestId('workspace-craft')).toBeVisible();
                await expect(page.getByTestId(item.anchor)).toBeVisible({ timeout: 30_000 });
                if (item.name === 'catalog') {
                    await expect(page.getByTestId(`dataset-open-${fixture.dataset}`)).toBeVisible();
                }
                for (const width of [1440, 390]) {
                    await page.setViewportSize({ width, height: 900 });
                    await page.getByTestId(item.anchor).scrollIntoViewIfNeeded();
                    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), item.name).toBe(true);
                    await page.screenshot({ path: `../../../.state/scrollcraft-workspaces-browser/${item.name}-${reducedMotion}-${width}.png`, animations: 'disabled' });
                }
                console.info(`Checked ${item.name} (${reducedMotion})`);
            }
            await page.setViewportSize({ width: 1440, height: 900 });
            await page.goto('/datasets/new');
            await page.getByTestId('dataset-new-name').fill('Working surface check');
            await page.getByTestId('dataset-new-next').click();
            await expect(page.getByTestId('create-step-task')).toHaveAttribute('aria-current', 'step');
            await page.getByTestId('create-step-meta').click();
            await expect(page.getByTestId('dataset-new-name')).toHaveValue('Working surface check');
            await page.goto('/training?tab=setup');
            await page.getByTestId('training-name').fill('Layout preview');
            await expect(page.getByTestId('training-name')).toHaveValue('Layout preview');
            await page.goto(`/datasets/${prelabelDataset}?tab=members&personnel=tasks`);
            await page.getByTestId('prelabel-start').click();
            await expect(page.getByTestId('prelabel-endpoint-dialog')).toBeVisible();
            await page.getByTestId('prelabel-url').fill('https://example.com/v1');
            await page.getByTestId('prelabel-add-endpoint').click();
            await page.getByTestId('prelabel-replica-0').fill('https://example.net/v1');
            await page.getByTestId('prelabel-add-endpoint').click();
            await page.getByTestId('prelabel-replica-1').fill('https://example.org/v1');
            await page.locator('#prelabel-concurrency').fill('8');
            for (const width of [1440, 390]) {
                await page.setViewportSize({ width, height: 900 });
                await page.getByTestId('prelabel-replica-1').scrollIntoViewIfNeeded();
                const content = page.locator('.hub-prelabel-drawer.ant-drawer-content');
                expect(await content.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
                const primary = await page.locator('#prelabel-concurrency').boundingBox();
                const replica = await page.locator('#prelabel-replica-concurrency-0').boundingBox();
                expect(replica?.x).toBeCloseTo(primary!.x, 0);
                expect(replica?.width).toBeCloseTo(primary!.width, 0);
                await page.screenshot({ path: `../../../.state/scrollcraft-workspaces-browser/prelabel-${reducedMotion}-${width}.png`, animations: 'disabled' });
            }
            await page.getByTestId('prelabel-remove-endpoint-1').click();
            await expect(page.getByTestId('prelabel-replica-1')).toHaveCount(0);
            await expect(page.getByTestId('prelabel-url')).toHaveValue('https://example.com/v1');
            await page.goto(`/datasets/${fixture.dataset}?tab=viewer`);
            await page.getByTestId(/^image-open-/).first().click();
            const imageCanvas = page.getByTestId('image-label-canvas');
            await expect(imageCanvas.locator('img')).toBeVisible();
            for (const width of [1440, 390]) {
                await page.setViewportSize({ width, height: 900 });
                const sizes = await imageCanvas.locator('img').evaluate(async (image: HTMLImageElement) => {
                    await image.decode();
                    for (let frame = 0; frame < 8; frame++) await new Promise(requestAnimationFrame);
                    const widths: number[] = [];
                    for (let frame = 0; frame < 20; frame++) {
                        await new Promise(requestAnimationFrame);
                        widths.push(image.clientWidth);
                    }
                    return [...new Set(widths)];
                });
                expect(sizes[0]).toBeGreaterThan(0);
                expect(sizes, 'Image layout must remain stable while popup motion completes').toHaveLength(1);
                await page.screenshot({ path: `../../../.state/scrollcraft-workspaces-browser/image-${reducedMotion}-${width}.png`, animations: 'disabled' });
            }
            await page.setViewportSize({ width: 1440, height: 900 });
            await page.goto(`/tasks/${fixture.task}/jobs/${fixture.job}?frame=1`);
            const canvas = page.locator('#cvat_canvas_background');
            await expect(canvas).toBeVisible({ timeout: 30_000 });
            await canvas.evaluate(async (node) => {
                const animations: Animation[] = [];
                for (let parent: Element | null = node; parent; parent = parent.parentElement) {
                    animations.push(...parent.getAnimations().filter((animation) =>
                        animation.effect?.getComputedTiming().iterations !== Infinity));
                }
                await Promise.all(animations.map((animation) => animation.finished));
            });
            const before = await canvas.boundingBox();
            await page.getByTestId('cvat-review-menu').click();
            await expect(page.getByTestId('cvat-review-panel')).toBeVisible();
            const after = await canvas.boundingBox();
            for (const dimension of ['x', 'y', 'width', 'height'] as const) {
                expect(after![dimension]).toBeCloseTo(before![dimension], 0);
            }
            await expect(page.getByTestId('frame-rejected-next')).toBeEnabled();
            await page.getByTestId('frame-rejected-next').click();
            await expect(page.locator('.cvat-player-frame-selector input')).toHaveValue('2');
            await expect(page.getByTestId('cvat-review-panel')).toBeVisible();
            await page.screenshot({ path: `../../../.state/scrollcraft-workspaces-browser/cvat-${reducedMotion}.png`, animations: 'disabled' });
            await page.getByTestId('cvat-review-close').click();
            await expect(page.getByTestId('cvat-review-menu')).toBeFocused();
        } finally {
            const removed = await page.request.delete(`/api/dataset-hub/v1/datasets/${prelabelDataset}`, { headers });
            expect(removed.status(), await removed.text()).toBe(204);
            await context.close();
        }

        const partner = await browser.newContext({ reducedMotion });
        await authorizeLocalRequests(partner, baseURL, fixture.tokens.reviewer);
        try {
            const page = await partner.newPage();
            page.setDefaultTimeout(15_000);
            page.on('pageerror', (error) => errors.push(error.message));
            await page.goto('/partner');
            await expect(page.getByTestId('partner-portal')).toBeVisible();
            await expect(page.getByTestId(`engagement-work-${fixture.engagement}`)).toBeVisible();
            if (reducedMotion === 'reduce') {
                await expect(page.locator('.partner-main-tabs > .ant-tabs-content-holder > .ant-tabs-content > .ant-tabs-tabpane-active'))
                    .toHaveCSS('animation-name', 'none');
            }
            for (const width of [1440, 390]) {
                await page.setViewportSize({ width, height: 900 });
                expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
                await page.screenshot({ path: `../../../.state/scrollcraft-workspaces-browser/partner-${reducedMotion}-${width}.png`, animations: 'disabled' });
            }
        } finally { await partner.close(); }
    }
    const native = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await authorizeLocalRequests(native, baseURL, fixture.tokens.admin);
    try {
        const page = await native.newPage();
        page.setDefaultTimeout(15_000);
        page.on('pageerror', (error) => errors.push(error.message));
        for (const screen of ['projects', 'tasks', 'jobs', 'profile']) {
            if (screen === 'profile') {
                await page.goto('/profile');
                await expect(page.getByTestId('personal-profile-page')).toBeVisible();
            } else {
                const [response] = await Promise.all([
                    page.waitForResponse((result) => new URL(result.url()).pathname === `/api/${screen}` &&
                        result.request().method() === 'GET'),
                    page.goto(`/${screen}`),
                ]);
                expect(response.ok(), await response.text()).toBe(true);
                await expect(page.locator('.cvat-spinner')).toBeHidden();
                if (screen === 'jobs') await expect(page.getByTestId(`job-card-${fixture.job}`)).toBeVisible();
            }
            await expect(page.getByTestId('workspace-craft')).toBeVisible();
            await page.screenshot({ path: `../../../.state/scrollcraft-workspaces-browser/native-${screen}.png`, animations: 'disabled' });
        }
    } finally { await native.close(); }
    const guest = await browser.newContext({ viewport: { width: 390, height: 844 } });
    try {
        const page = await guest.newPage();
        await page.goto('/auth/login');
        await expect(page.getByTestId('login-panel')).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.screenshot({ path: '../../../.state/scrollcraft-workspaces-browser/login-mobile.png', animations: 'disabled' });
    } finally { await guest.close(); }
    expect(errors).toEqual([]);
});
