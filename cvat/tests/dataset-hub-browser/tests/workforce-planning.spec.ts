import { readFileSync } from 'node:fs';
import { test, expect } from '@playwright/test';

test('workforce draft preparation preserves native assignments', async ({ page }) => {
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
  const settingsResponse = await page.request.get(base, { headers });
  expect(settingsResponse.status()).toBe(200);
  const settings = await settingsResponse.json();
  expect(settings.activation).toBe('draft');
  const team = {
    revision: 0, manager_id: fixture.admin_hub_id,
    reviewer_ids: [settings.people.find((person: { id: string; annotator_only: boolean }) => person.id !== fixture.admin_hub_id && !person.annotator_only).id],
    annotator_ids: [settings.people.find((person: { annotator_only: boolean }) => person.annotator_only).id],
  };
  const saved = await page.request.put(`${base}/team`, { headers, data: team });
  expect(saved.status()).toBe(200);
  expect((await page.request.put(`${base}/team`, { headers, data: team })).status()).toBe(409);
  expect((await page.request.put(`${base}/team`, { headers, data: { ...team, revision: 1, reviewer_ids: [team.manager_id] } })).status()).toBe(422);
  const quota = await page.request.put(`${base}/quota`, { headers, data: {
    revision: settings.quota?.revision ?? 0, max_active_jobs: 2, max_rejections_per_unit: 3,
  } });
  expect(quota.status()).toBe(200);
  await page.goto(`/datasets/${fixture.planning_dataset}?tab=members`);
  await page.getByTestId('workforce-planning-tab').click();
  await expect(page.getByTestId('workforce-planning')).toBeVisible();
  await page.getByTestId('workforce-team-reviewers').click();
  await expect(page.getByTestId(`workforce-role-option-${fixture.admin_hub_id}`)).toHaveClass(/ant-select-item-option-disabled/);
  await page.keyboard.press('Escape');
  await expect(page.locator('#max_active_jobs')).toHaveValue('2');
  const teamSave = page.waitForResponse((response) => response.url().endsWith('/planning/team') && response.request().method() === 'PUT');
  await page.getByTestId('workforce-team-save').click();
  expect((await teamSave).status()).toBe(200);
  await page.getByTestId('workforce-preview').click();
  await expect(page.getByTestId('workforce-preview-table')).toBeVisible();
  await page.locator('#max_active_jobs').fill('3');
  await expect(page.getByTestId('workforce-preview')).toBeDisabled();
  await expect(page.getByTestId('workforce-preview-table')).toHaveCount(0);
  const quotaSave = page.waitForResponse((response) => response.url().endsWith('/planning/quota') && response.request().method() === 'PUT');
  await page.getByTestId('workforce-quota-save').click();
  expect((await quotaSave).status()).toBe(200);
  await expect(page.getByTestId('workforce-preview')).toBeEnabled();
  const capacityApply = page.waitForResponse((response) => response.url().endsWith('/planning/capacity') && response.request().method() === 'POST');
  await page.getByTestId('workforce-capacity-activate').click();
  expect((await capacityApply).status()).toBe(200);
  const activeSettings = await page.request.get(base, { headers });
  expect((await activeSettings.json()).active_max_jobs).toBe(3);
  await page.getByTestId('workforce-preview').click();
  await expect(page.getByTestId('workforce-allocate')).toBeDisabled();
  const preview = await page.request.get(`${base}/preview`, { headers });
  expect(preview.status()).toBe(200);
  expect((await preview.json()).items).toEqual([]);
  await page.screenshot({ path: '../../../.state/workforce-planning.png', fullPage: true });
  expect(errors).toEqual([]);
});
