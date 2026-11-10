import { test, expect } from '@playwright/test';
import fs from 'node:fs';

const fixturePath = process.env.TASK_COVERAGE_FIXTURE;
if (!fixturePath) throw new Error('TASK_COVERAGE_FIXTURE must identify a disposable Detection + QA dataset');
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));

test('one dataset shows both task badges and independent coverage through task filters', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1500, height: 1000 },
        extraHTTPHeaders: { Authorization: `Token ${fixture.token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto('/datasets');
    const id = fixture.dataset_id;
    await expect(page.getByTestId(`dataset-open-${id}`)).toHaveCount(1);
    for (const task of ['object-detection', 'visual-question-answering']) {
        await expect(page.getByTestId(`dataset-task-${id}-${task}`)).toBeVisible();
    }
    await expect(page.getByTestId(`dataset-coverage-${id}-object-detection`)).toContainText('3/3 ảnh');
    await expect(page.getByTestId(`dataset-coverage-${id}-object-detection`).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100');
    await expect(page.getByTestId(`dataset-coverage-${id}-visual-question-answering`)).toContainText('1/3 ảnh');
    await expect(page.getByTestId(`dataset-coverage-${id}-visual-question-answering`)).toContainText('33%');
    await expect(page.getByTestId('filter-group-tasks')).toHaveAttribute('aria-expanded', 'true');
    await page.getByTestId('filter-search-tasks').fill('Visual Question');
    await page.getByTestId('filter-tasks-visual-question-answering').click();
    await expect(page.getByTestId(`dataset-open-${id}`)).toHaveCount(1);
    await page.getByTestId('filter-search-tasks').fill('Object Detection');
    await page.getByTestId('filter-tasks-object-detection').click();
    await expect(page.getByTestId(`dataset-open-${id}`)).toHaveCount(1);
    await page.getByTestId('filter-search-tasks').fill('');
    await page.screenshot({ path: '/tmp/dataset-task-coverage.png', fullPage: true });
    expect(errors).toEqual([]);
    await context.close();
});
