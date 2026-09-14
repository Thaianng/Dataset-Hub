import { readFileSync } from 'node:fs';
import { test, expect } from '@playwright/test';

test('account management separates annotators from Dataset Hub users', async ({ page }) => {
  const fixture: { admin_password: string } = JSON.parse(
    readFileSync(new URL('../../../../.state/roles-fixture.json', import.meta.url), 'utf8'),
  );
  const credentials = { username: 'roles-check-admin', password: fixture.admin_password };
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));

  await page.goto('/auth/login?next=/admin/users');
  await page.locator('#credential').fill(credentials.username);
  await page.locator('#password').fill(credentials.password);
  await page.locator('button[type="submit"]').click();

  await expect(page.getByTestId('AdminUsersPage')).toBeVisible();
  await expect(page.getByRole('tab', { name: /Annotator/ })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByTestId('annotator-performance-summary')).toBeVisible();
  await expect(page.getByTestId('annotator-performance-table')).toBeVisible();
  expect(await page.getByTestId('annotator-performance-table-wrap').evaluate(
    (element) => element.scrollWidth <= element.clientWidth,
  )).toBe(true);
  const firstJobsButton = page.getByTestId(/^annotator-jobs-/).first();
  await expect(firstJobsButton).toBeVisible();
  await firstJobsButton.click();
  await expect(page.getByTestId('annotator-assignments-drawer')).toBeVisible();
  await expect(page.getByTestId('annotator-assigned-jobs')).toBeVisible();
  await expect(page.getByTestId(/^annotator-assigned-job-/).first()).toBeVisible();
  await expect(page).toHaveURL(/\/admin\/users/);
  await expect(page.getByTestId('annotator-assigned-jobs').getByRole('link')).toHaveCount(0);
  await page.screenshot({ path: '../../../.state/account-tabs-assignments.png', fullPage: true });
  await page.getByTestId('annotator-jobs-close').click();
  await expect(page.getByTestId('annotator-assignments-drawer')).toHaveCount(0);
  await expect(page.getByTestId('annotator-assigned-jobs')).toHaveCount(0);
  await expect(page.getByTestId('AdminUsersPage')).toBeVisible();
  await firstJobsButton.click();
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('annotator-assignments-drawer')).toHaveCount(0);
  await expect(page.getByTestId('AdminUsersPage')).toBeVisible();
  await page.screenshot({ path: '../../../.state/account-tabs-annotators.png', fullPage: true });

  await page.getByRole('tab', { name: /Người dùng Dataset Hub/ }).click();
  await expect(page.getByRole('heading', { name: 'Người dùng Dataset Hub' })).toBeVisible();
  await expect(page.getByTestId('annotator-performance-summary')).toHaveCount(0);
  await page.screenshot({ path: '../../../.state/account-tabs.png', fullPage: true });
  expect(errors).toEqual([]);
});
