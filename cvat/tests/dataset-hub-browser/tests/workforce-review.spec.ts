import { readFileSync } from 'node:fs';
import { test, expect } from '@playwright/test';

test('manager accepts a reviewed job from Hub', async ({ page }) => {
  const fixture = JSON.parse(readFileSync(new URL('../../../../.state/roles-fixture.json', import.meta.url), 'utf8'));
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/auth/login?next=/admin/users');
  await page.locator('#credential').fill('roles-check-admin');
  await page.locator('#password').fill(fixture.admin_password);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByTestId('AdminUsersPage')).toBeVisible();
  const base = `/v1/datasets/${fixture.planning_dataset}/workforce/planning`;
  const headers = { 'X-API-Key': fixture.admin_key };
  const settings = await (await page.request.get(base, {headers})).json();
  const team = {
    revision: 0, manager_id: fixture.admin_hub_id,
    reviewer_ids: [settings.people.find((p: {id: string; annotator_only: boolean}) => p.id !== fixture.admin_hub_id && !p.annotator_only).id],
    annotator_ids: [settings.people.find((p: {annotator_only: boolean}) => p.annotator_only).id],
  };
  expect((await page.request.put(`${base}/team`, {headers, data: team})).status()).toBe(200);
  const quotaResponse = await page.request.put(`${base}/quota`, {headers, data: {
    revision: settings.quota?.revision ?? 0, max_active_jobs: 100, max_rejections_per_unit: 2,
  }});
  expect(quotaResponse.status()).toBe(200);
  const quota = await quotaResponse.json();
  expect((await page.request.post(`${base}/capacity`, {headers, data: {quota_revision: quota.revision, capacity_revision: 0}})).status()).toBe(200);
  await page.goto(`/datasets/${fixture.planning_dataset}?tab=members`);
  await expect(page.getByTestId(`workforce-review-${fixture.review_job}`)).toBeVisible();
  await expect(page.getByTestId(`workforce-assignee-${fixture.review_job}`).locator('input')).toBeDisabled();
  await page.getByTestId(`workforce-review-${fixture.review_job}`).click();
  await expect(page.locator('#workforce-review-confirm')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('#workforce-review-confirm')).toHaveCount(0);
  await expect(page.getByTestId('workforce-panel')).toBeVisible();
  await page.getByTestId(`workforce-review-${fixture.review_job}`).click();
  const response = page.waitForResponse((r) => r.url().endsWith(`/jobs/${fixture.review_job}/review`) && r.request().method() === 'POST');
  await page.locator('#workforce-review-confirm').click();
  expect((await response).status()).toBe(200);
  await expect(page.locator('#workforce-review-confirm')).toHaveCount(0);
  await expect(page.getByTestId(`workforce-review-${fixture.review_job}`)).toHaveCount(0);
  await expect(page.getByTestId(`workforce-reject-${fixture.review_job}`)).toBeVisible();
  await page.screenshot({path: '../../../.state/workforce-review.png', fullPage: true});
  await page.setViewportSize({width: 1024, height: 768});
  await expect(page.getByTestId('workforce-panel')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  const refreshBox = await page.getByTestId('workforce-refresh').boundingBox();
  expect(refreshBox).not.toBeNull();
  expect(refreshBox!.x + refreshBox!.width).toBeLessThanOrEqual(1024);
  expect(await page.getByTestId('workforce-panel').evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
  await page.screenshot({path: '../../../.state/workforce-review-1024.png', fullPage: true});
  expect(errors).toEqual([]);
});
