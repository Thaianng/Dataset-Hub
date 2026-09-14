import { test, expect } from '@playwright/test';
import fs from 'node:fs';

const fixturePath = process.env.ACCOUNT_ROLES_FIXTURE;
if (!fixturePath) throw new Error('An isolated account fixture is required');
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));

test('account page shows global annotator performance and switches views', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1600, height: 1000 }, extraHTTPHeaders: { Authorization: `Token ${fixture.admin_token}` } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const loaded = page.waitForResponse((response) => response.url().includes('/admin/annotators/performance?'));
    await page.goto('http://localhost:8086/admin/users');
    const response = await loaded;
    expect(response.ok()).toBe(true);
    const result = await response.json();
    expect(result.items.find((row: {user_id: number}) => row.user_id === fixture.annotator.id).submissions).toBe(2);
    await expect(page.getByTestId('annotator-performance-summary')).toBeVisible();
    await page.screenshot({ path: '/tmp/performance-period.png', fullPage: true });
    await page.getByTestId('annotator-performance-view').click();
    await page.getByTestId('annotator-performance-view').locator('input').press('ArrowDown');
    await page.getByTestId('annotator-performance-view').locator('input').press('Enter');
    await expect(page.getByTestId('annotator-performance-table').locator('.ant-progress')).not.toHaveCount(0);
    const changed = page.waitForResponse((item) => item.url().includes('/admin/annotators/performance?days=30'));
    await page.getByTestId('annotator-performance-days').click();
    await page.getByTestId('annotator-performance-days').locator('input').press('ArrowDown');
    await page.getByTestId('annotator-performance-days').locator('input').press('Enter');
    expect((await changed).ok()).toBe(true);
    expect(errors).toEqual([]);
    await context.close();
});
