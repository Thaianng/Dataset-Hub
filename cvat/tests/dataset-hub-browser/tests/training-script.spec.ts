import { test, expect } from '@playwright/test';
import fs from 'node:fs';

// The disposable root contains .env (SCRIPT_CHECK=verified), converted/, and Data/<task>/<dataset>/images + labels.
const fixturePath = process.env.TRAINING_SCRIPT_FIXTURE;
if (!fixturePath) throw new Error('TRAINING_SCRIPT_FIXTURE must identify disposable Frontier data and a test admin');
const fixture: { admin_token: string; working_directory: string; data_root: string; gpu_device: number | null } = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));

test('Bash upload confirms paths, environment and actual GPU availability', async ({ browser }) => {
    test.setTimeout(180_000);
    const context = await browser.newContext({ viewport: { width: 1500, height: 1100 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto('/training?tab=scripts');
    await expect(page.getByTestId('training-script-form')).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId('training-script-start')).toBeDisabled();
    expect(fixture.working_directory).toMatch(/^\/[A-Za-z0-9/_.-]+$/);
    const inspected = page.waitForResponse((response) => response.url().endsWith('/v1/training/scripts/inspect'));
    await page.getByTestId('training-script-file').setInputFiles({ name: 'browser-check.sh', mimeType: 'text/x-shellscript',
        buffer: Buffer.from(`#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="${fixture.working_directory}"
cd "$REPO_ROOT"
DATA_ROOT="\${DATA_ROOT:-\${REPO_ROOT}/converted}"
OUTPUT_DIR="\${OUTPUT_DIR:-\${REPO_ROOT}/output}"
source "$REPO_ROOT/.env"
source "$HOME/Dataset-Hub/.venv/bin/activate"
export CUDA_VISIBLE_DEVICES=99
export NPROC_PER_NODE=99
mkdir -p "$OUTPUT_DIR"
printf 'BROWSER_GPU=%s/%s\\n' "$CUDA_VISIBLE_DEVICES" "$NPROC_PER_NODE"
printf 'BROWSER_ENV=%s\\n' "$SCRIPT_CHECK"
sleep 2
`) });
    expect((await inspected).status()).toBe(200);
    await expect(page.getByTestId('training-script-cwd')).toHaveValue(fixture.working_directory);
    await expect(page.getByTestId('training-script-data')).toHaveValue(fixture.data_root);
    await expect(page.getByTestId('training-script-path-data_root')).toContainText(`${fixture.working_directory}/converted`);
    await expect(page.getByTestId('training-script-path-environment_file')).toContainText(`${fixture.working_directory}/.env`);
    await expect(page.getByTestId('training-script-path-virtual_environment')).toContainText('/Dataset-Hub/.venv');
    await expect(page.getByTestId('training-script-start')).toBeDisabled();
    await page.getByTestId('training-script-confirm').check();
    await page.getByTestId('training-script-data').fill(`${fixture.working_directory}/missing`);
    await expect(page.getByTestId('training-script-confirm')).not.toBeChecked();
    const missingCheck = page.waitForResponse((response) => response.url().endsWith('/v1/training/scripts/inspect'));
    await page.getByTestId('training-script-inspect').click();
    expect((await missingCheck).status()).toBe(200);
    await page.getByTestId('training-script-confirm').check();
    await expect(page.getByTestId('training-script-start')).toBeDisabled();
    await page.getByTestId('training-script-data').fill(fixture.data_root);
    const checked = page.waitForResponse((response) => response.url().endsWith('/v1/training/scripts/inspect'));
    await page.getByTestId('training-script-inspect').click();
    expect((await checked).status()).toBe(200);
    await page.getByTestId('training-script-confirm').check();
    await page.screenshot({ path: '/tmp/training-script-confirm.png', fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.getByTestId('training-script-form').evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: '/tmp/training-script-mobile.png', fullPage: true });
    await page.setViewportSize({ width: 1500, height: 1100 });
    await page.getByTestId('training-script-gpus').click();
    if (fixture.gpu_device === null) {
        const status = await (await page.request.get('/api/dataset-hub/v1/training/gpus')).json();
        expect(status.free_count).toBe(0);
        for (const gpu of status.gpus) await expect(page.getByTestId(`training-script-gpu-option-${gpu.index}`)).toHaveClass(/ant-select-item-option-disabled/);
        await expect(page.getByTestId('training-script-start')).toBeDisabled();
        console.log('Path and environment confirmation passed; both occupied GPUs correctly prevent launch');
        expect(errors).toEqual([]);
        await context.close();
        return;
    }
    await page.getByTestId(`training-script-gpu-option-${fixture.gpu_device}`).click();
    await page.getByTestId('training-script-cwd').click();
    await expect(page.getByTestId('training-script-start')).toBeEnabled();
    const started = page.waitForResponse((response) => response.url().endsWith('/v1/training/scripts') && response.request().method() === 'POST');
    await page.getByTestId('training-script-start').click();
    const response = await started;
    expect(response.status()).toBe(202);
    const run: string = (await response.json()).run;
    await expect(page.getByTestId('training-sync-detail')).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId('training-monitor')).toBeVisible({ timeout: 30_000 });
    await expect.poll(async () => {
        const rows: Array<{ id: string; sync: { state: string } | null }> = await (await page.request.get('/api/dataset-hub/v1/training/scripts')).json();
        return rows.find((row) => row.id === run)?.sync?.state;
    }, { timeout: 90_000 }).toBe('succeeded');
    const metrics = await (await page.request.get(`/api/dataset-hub/v1/training/runs/${run}/metrics`)).json();
    expect(metrics.log_tail).toContain(`BROWSER_GPU=${fixture.gpu_device}/1`);
    expect(metrics.log_tail).toContain('BROWSER_ENV=verified');
    await page.getByTestId('training-detail-close').click();
    await expect(page.getByTestId(`training-sync-state-${run}`)).toHaveText('Đã đồng bộ', { timeout: 30_000 });
    expect(errors).toEqual([]);
    await context.close();
});
