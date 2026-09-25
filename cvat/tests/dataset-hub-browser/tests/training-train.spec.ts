import { test, expect } from '@playwright/test';
import fs from 'node:fs';

// A disposable admin and a saved plan whose data is not in the workspace yet (see .state/training-train-e2e.py).
const fixturePath = process.env.TRAINING_TRAIN_FIXTURE;
if (!fixturePath) throw new Error('TRAINING_TRAIN_FIXTURE must point to a disposable training plan');
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));

test('Train starts the run and switches to the monitor', async ({ browser }) => {
    test.setTimeout(180_000);
    const context = await browser.newContext({ viewport: { width: 1500, height: 1100 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto('/training');
    const train = page.getByTestId(`training-train-${fixture.plan}`);
    await expect(train).toBeVisible({ timeout: 30000 });
    const started = page.waitForResponse((response) => response.url().endsWith(`/v1/training/plans/${fixture.plan}/train`));
    await train.click();
    const response = await started;
    expect(response.status()).toBe(202);
    expect((await response.json()).run).toBe(fixture.plan);
    await expect(page).toHaveURL(new RegExp(`/training\\?view=monitor&run=${fixture.plan}$`));
    await expect(page.getByTestId('training-monitor')).toBeVisible();
    await expect(page.getByTestId('training-run-phase')).toHaveText(/Đang tải dữ liệu|Đang khởi động|Đang train/, { timeout: 60000 });
    await page.screenshot({ path: '/tmp/training-train-started.png', fullPage: true });
    // The saved plan now offers to watch the live run instead of starting another.
    await page.getByRole('tab', { name: 'Cấu hình & chạy' }).click();
    await expect(page.getByTestId(`training-watch-${fixture.plan}`)).toBeVisible({ timeout: 60000 });
    await page.getByTestId(`training-watch-${fixture.plan}`).click();
    await expect(page).toHaveURL(new RegExp(`run=${fixture.plan}$`));
    expect(errors).toEqual([]);
    await context.close();
});

test('finished run shows its curves', async ({ browser }) => {
    test.skip(!process.env.TRAINING_EXPECT_FINISHED, 'run after the training ended');
    const context = await browser.newContext({ viewport: { width: 1500, height: 1100 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    await page.goto(`/training?view=monitor&run=${fixture.plan}`);
    await expect(page.getByTestId('training-run-phase')).toHaveText('Hoàn tất', { timeout: 60000 });
    await expect(page.getByTestId('training-chart-Loss')).toBeVisible();
    await page.screenshot({ path: '/tmp/training-train-finished.png', fullPage: true });
    await context.close();
});

test('a live run can be stopped from the monitor', async ({ browser }) => {
    test.skip(!process.env.TRAINING_STOP, 'run while the plan is training');
    test.setTimeout(900_000);
    const context = await browser.newContext({ viewport: { width: 1500, height: 1100 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    await page.goto(`/training?view=monitor&run=${fixture.plan}`);
    // Wait for the first logged step, so the stop hits ms-swift itself and not the download.
    await expect(page.getByTestId('training-run-phase')).toHaveText('Đang train', { timeout: 800_000 });
    await page.getByTestId('training-run-stop').click();
    const stopped = page.waitForResponse((response) => response.url().endsWith(`/v1/training/runs/${fixture.plan}/stop`));
    await page.getByRole('button', { name: 'Dừng', exact: true }).last().click();
    expect((await stopped).status()).toBe(200);
    await expect(page.getByTestId('training-run-phase')).toHaveText('Đã dừng', { timeout: 60_000 });
    await expect(page.getByTestId('training-run-stop')).toHaveCount(0);
    await page.screenshot({ path: '/tmp/training-train-stopped.png', fullPage: true });
    await context.close();
});
