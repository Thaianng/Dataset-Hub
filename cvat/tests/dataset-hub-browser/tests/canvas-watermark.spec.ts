import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import { test, expect } from '@playwright/test';

test('the labelling team gets a tiled do-not-share watermark that names them and never blocks the canvas', async ({ page }) => {
  await page.goto('/auth/login');
  const source = stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/annotation-page/canvas/views/canvas2d/watermark.ts', import.meta.url), 'utf8'));
  await page.setViewportSize({ width: 1200, height: 760 });
  const result = await page.evaluate(async (code) => {
    const moduleUrl = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
    const model = await import(moduleUrl) as typeof import('../../../cvat-ui/src/components/annotation-page/canvas/views/canvas2d/watermark');
    URL.revokeObjectURL(moduleUrl);
    const shown = [
      model.showsWatermark({ accountType: 'annotator' }),
      model.showsWatermark({ accountType: 'user_hub', partner: { id: 3, role: 'reviewer' } }),
      model.showsWatermark({ accountType: 'admin_hub' }),
      model.showsWatermark({ accountType: 'user_hub' }),
      model.showsWatermark(null),
    ];
    const background = model.watermarkBackground(['Tuyệt đối không chia sẻ tài liệu này', 'ann<o>&"tator']);
    document.body.innerHTML = `<div id="stage" style="position:relative;width:1200px;height:760px;background:#fff;overflow:hidden;font:13px Arial">
      <div style="padding:24px 32px;width:640px"><h3 style="margin:0 0 8px">HÓA ĐƠN GIÁ TRỊ GIA TĂNG</h3>
      <table style="border-collapse:collapse;width:100%">${Array.from({ length: 14 }, (_, i) =>
        `<tr><td style="border:1px solid #333;padding:3px 6px">Mặt hàng số ${i + 1} – Bút bi Thiên Long</td><td style="border:1px solid #333;padding:3px 6px;text-align:right">${(i + 1) * 12500} đ</td></tr>`).join('')}</table></div>
      <div style="position:absolute;right:0;top:0;width:520px;height:760px;background:linear-gradient(135deg,#1b2a3a,#4a3b2a)"></div>
      <button id="under" style="position:absolute;left:40px;bottom:40px">Vẽ khung</button>
      <div id="mark" style="position:absolute;inset:0;z-index:10;pointer-events:none;background-repeat:repeat"></div></div>`;
    const mark = document.getElementById('mark')!;
    Object.assign(mark.style, background);
    const image = new Image();
    image.src = background.backgroundImage.slice(5, background.backgroundImage.indexOf('")') );
    await image.decode();
    const under = document.getElementById('under')!;
    const box = under.getBoundingClientRect();
    const hit = document.elementFromPoint(box.left + 5, box.top + 5);
    const svg = decodeURIComponent(image.src.split(',')[1]);
    return { shown, decoded: image.naturalWidth, hitsButton: hit === under, svg };
  }, source);
  expect(result.shown).toEqual([true, true, false, false, false]);
  expect(result.decoded).toBeGreaterThan(0);
  expect(result.hitsButton).toBe(true);
  expect(result.svg).toContain('Tuyệt đối không chia sẻ tài liệu này');
  expect(result.svg).toContain('ann&#60;o&#62;&#38;&#34;tator');
  if (process.env.WATERMARK_SHOT) await page.locator('#stage').screenshot({ path: process.env.WATERMARK_SHOT });
});
