import { readFileSync } from 'node:fs';
import { test, expect } from '@playwright/test';

test('partner declares classes for unlabeled images before job creation', async ({ page }) => {
    test.skip(!process.env.CVAT_PROVISION_LABEL_FIXTURE, 'Requires an isolated partner and three empty datasets');
    test.setTimeout(90_000);
    const fixture: { tokens: { partner: string }; engagements: { id: number; kind: string }[] } =
        JSON.parse(readFileSync(process.env.CVAT_PROVISION_LABEL_FIXTURE!, 'utf8'));
    expect(fixture.engagements.map((item) => item.kind)).toEqual(['new', 'configured', 'kie']);
    await page.context().setExtraHTTPHeaders({ Authorization: `Token ${fixture.tokens.partner}` });
    await page.setViewportSize({ width: 1400, height: 1000 });
    const errors: string[] = [];
    const submissions: { task: string; labels: string[] }[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (request) => {
        if (request.method() === 'POST' && /\/engagements\/\d+\/provision$/.test(new URL(request.url()).pathname)) {
            submissions.push(request.postDataJSON());
        }
    });
    await page.goto('/partner');
    const open = page.getByTestId('partner-provision');
    await expect(open).toBeEnabled();
    await open.click();
    const submit = page.getByTestId('partner-provision-submit');
    await submit.click();
    await expect(page.getByTestId('partner-provision-labels-field').locator('.ant-form-item-explain-error')).toBeVisible();
    expect(submissions).toHaveLength(0);
    const input = page.getByTestId('partner-provision-labels').locator('input');
    for (const name of ['Table', 'Paragraph']) {
        await input.fill(name);
        await input.press('Enter');
    }
    let queued = page.waitForResponse((response) => response.url().endsWith(`/engagements/${fixture.engagements[0].id}/provision`));
    await submit.click();
    expect((await queued).status()).toBe(202);
    expect(submissions[0]).toMatchObject({ task: 'object-detection', labels: ['Table', 'Paragraph'] });
    await expect(page.getByRole('dialog')).toHaveCount(0);

    // A KIE dataset has no reserved KIE label any more: each entered class is a field.
    for (const [index, task, fields] of [[1, 'object-detection', []], [2, 'key-information-extraction', ['so_tien']]] as const) {
        const select = page.getByTestId('partner-engagement-select');
        await select.click();
        await select.locator('input').press('ArrowDown');
        await select.locator('input').press('Enter');
        await expect(open).toBeEnabled();
        await open.click();
        if (fields.length) {
            await submit.click();
            await expect(page.getByTestId('partner-provision-labels-field').locator('.ant-form-item-explain-error')).toBeVisible();
            await input.fill(fields[0]);
            await input.press('Enter');
        }
        queued = page.waitForResponse((response) => response.url().endsWith(`/engagements/${fixture.engagements[index].id}/provision`));
        await submit.click();
        expect((await queued).status()).toBe(202);
        expect(submissions[index]).toMatchObject({ task, labels: [...fields] });
        await expect(page.getByRole('dialog')).toHaveCount(0);
    }
    expect(errors).toEqual([]);
});
