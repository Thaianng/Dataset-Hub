import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import { test, expect } from '@playwright/test';

test('every account gets a tiled do-not-share watermark that names them and never blocks the canvas', async ({ page }) => {
  await page.goto('/auth/login');
  const source = stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/annotation-page/canvas/views/canvas2d/watermark.ts', import.meta.url), 'utf8'));
  await page.setViewportSize({ width: 1200, height: 760 });
  const result = await page.evaluate(async (code) => {
    const moduleUrl = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
    const model = await import(moduleUrl) as typeof import('../../../cvat-ui/src/components/annotation-page/canvas/views/canvas2d/watermark');
    URL.revokeObjectURL(moduleUrl);
    const background = model.watermarkBackground(
      ['Tuyệt đối không chia sẻ tài liệu này', 'ann<o>&"tator'], 'Lộ dữ liệu cá nhân: phạt tới 1,5 tỷ đồng, có thể bị xử lý hình sự');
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
    // A line that leaves its tile is cut off, so every line must fit inside.
    document.body.insertAdjacentHTML('beforeend', svg.replace('<svg ', '<svg id="tile" '));
    const text = document.querySelector('#tile text')!.getBoundingClientRect();
    const tile = document.getElementById('tile')!.getBoundingClientRect();
    const fits = text.left >= tile.left && text.right <= tile.right && text.top >= tile.top && text.bottom <= tile.bottom;
    document.getElementById('tile')!.remove();
    return { decoded: image.naturalWidth, hitsButton: hit === under, svg, fits };
  }, source);
  expect(result.decoded).toBeGreaterThan(0);
  expect(result.hitsButton).toBe(true);
  expect(result.svg).toContain('Tuyệt đối không chia sẻ tài liệu này');
  expect(result.svg).toContain('ann&#60;o&#62;&#38;&#34;tator');
  expect(result.svg).toContain('phạt tới 1,5 tỷ đồng');
  expect(result.fits).toBe(true);
  if (process.env.WATERMARK_SHOT) await page.locator('#stage').screenshot({ path: process.env.WATERMARK_SHOT });
});

test('capture shortcuts cover the page and are reported; app shortcuts and print are told apart', async ({ page }) => {
  await page.goto('/auth/login');
  const source = stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/annotation-page/canvas/views/canvas2d/watermark.ts', import.meta.url), 'utf8'));
  await page.evaluate(() => (document.body as HTMLElement).focus());
  const result = await page.evaluate(async (code) => {
    const moduleUrl = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
    const model = await import(moduleUrl) as typeof import('../../../cvat-ui/src/components/annotation-page/canvas/views/canvas2d/watermark');
    URL.revokeObjectURL(moduleUrl);
    const log: string[] = [];
    const stop = model.watchCapture(window, {
      hide: () => log.push('hide'), reveal: () => log.push('reveal'), report: (kind) => log.push(`report:${kind}`),
    }, 'notice', 50);
    const press = (type: 'keydown' | 'keyup', key: string, mods: KeyboardEventInit = {}) =>
      window.dispatchEvent(new KeyboardEvent(type, { key, bubbles: true, cancelable: true, ...mods }));
    const wait = () => new Promise((resolve) => setTimeout(resolve, 120));
    const steps: Record<string, string[]> = {};
    const step = async (name: string, run: () => void) => { log.length = 0; run(); await wait(); steps[name] = [...log]; };
    // Win+Shift+S: the system takes S, so only modifiers reach the page.
    await step('system', () => { press('keydown', 'Meta', { metaKey: true }); press('keydown', 'Shift', { metaKey: true, shiftKey: true });
      press('keyup', 'Shift', { metaKey: true }); press('keyup', 'Meta'); });
    // Cmd+Shift+Z (redo) reaches the page: covered for a moment, not reported.
    await step('redo', () => { press('keydown', 'Meta', { metaKey: true }); press('keydown', 'Shift', { metaKey: true, shiftKey: true });
      press('keydown', 'z', { metaKey: true, shiftKey: true }); press('keyup', 'Shift', { metaKey: true }); press('keyup', 'Meta'); });
    await step('printscreen', () => press('keyup', 'PrintScreen'));
    let printBlocked = false;
    await step('print', () => { printBlocked = !window.dispatchEvent(new KeyboardEvent('keydown', { key: 'p', ctrlKey: true, bubbles: true, cancelable: true })); });
    let captureBlocked = false;
    await step('browser capture', () => { captureBlocked = !window.dispatchEvent(new KeyboardEvent('keydown', { key: 'S', code: 'KeyS',
      ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true })); });
    await step('typing', () => { press('keydown', 'a'); press('keydown', 'S', { shiftKey: true }); });
    stop();
    await step('stopped', () => press('keyup', 'PrintScreen'));

    const mark = document.createElement('div');
    Object.assign(mark.style, { position: 'absolute', inset: '0', zIndex: '10', width: '100px', height: '100px' }, model.watermarkBackground(['a', 'b']));
    document.body.append(mark);
    const baseline = model.watermarkState(mark);
    const same = model.watermarkState(mark) === baseline;
    mark.style.opacity = '0';
    const hiddenByOpacity = model.watermarkState(mark) !== baseline;
    mark.style.opacity = '';
    const sheet = document.createElement('style');
    sheet.textContent = 'div { background-image: none !important; }';
    document.head.append(sheet);
    const hiddenBySheet = model.watermarkState(mark) !== baseline;
    sheet.remove();
    mark.remove();
    const removed = model.watermarkState(mark) === null;
    return { steps, printBlocked, captureBlocked, same, hiddenByOpacity, hiddenBySheet, removed };
  }, source);
  expect(result.steps.system).toEqual(['hide', 'report:capture_shortcut', 'reveal']);
  expect(result.steps.redo).toEqual(['hide', 'reveal']);
  expect(result.steps.printscreen).toEqual(['hide', 'report:print_screen', 'reveal']);
  expect(result.steps.print).toEqual(['report:print']);
  expect(result.printBlocked).toBe(true);
  expect(result.steps['browser capture']).toEqual(['hide', 'report:capture_shortcut', 'reveal']);
  expect(result.captureBlocked).toBe(true);
  expect(result.steps.typing).toEqual([]);
  expect(result.steps.stopped).toEqual([]);
  expect(result).toMatchObject({ same: true, hiddenByOpacity: true, hiddenBySheet: true, removed: true });
});

test('on Windows the Windows key alone covers the page, even when the browser leaves metaKey unset', async ({ page }) => {
  await page.goto('/auth/login');
  const source = stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/annotation-page/canvas/views/canvas2d/watermark.ts', import.meta.url), 'utf8'));
  const result = await page.evaluate(async (code) => {
    const moduleUrl = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
    const model = await import(moduleUrl) as typeof import('../../../cvat-ui/src/components/annotation-page/canvas/views/canvas2d/watermark');
    URL.revokeObjectURL(moduleUrl);
    const run = async (platform: string, keys: [string, string, KeyboardEventInit?][]) => {
      const log: string[] = [];
      const stop = model.watchCapture(window, {
        hide: () => log.push('hide'), reveal: () => log.push('reveal'), report: (kind) => log.push(`report:${kind}`),
      }, 'notice', 50, platform);
      for (const [type, key, mods] of keys) window.dispatchEvent(new KeyboardEvent(type, { key, bubbles: true, cancelable: true, ...mods }));
      await new Promise((resolve) => setTimeout(resolve, 120));
      stop();
      return log;
    };
    const windows = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)';
    const mac = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)';
    return {
      // Win+Shift+S with metaKey left false: covered at the Windows key, reported when the system takes S.
      winShiftS: await run(windows, [['keydown', 'Meta'], ['keydown', 'Shift', { shiftKey: true }],
        ['keyup', 'Shift'], ['keyup', 'Meta']]),
      // Win+PrintScreen: the Windows key alone covers the page; nothing to report.
      winAlone: await run(windows, [['keydown', 'Meta', { metaKey: true }], ['keyup', 'Meta']]),
      // On a Mac, Cmd alone (Cmd+C, Cmd+Z) leaves the page alone.
      macCmd: await run(mac, [['keydown', 'Meta', { metaKey: true }], ['keydown', 'c', { metaKey: true }],
        ['keyup', 'c', { metaKey: true }], ['keyup', 'Meta']]),
      // Ctrl+Shift+S opens Edge Web Capture or Firefox Screenshots: cancelled, covered and reported.
      browserCapture: await run(windows, [['keydown', 'Control', { ctrlKey: true }],
        ['keydown', 'S', { ctrlKey: true, shiftKey: true, code: 'KeyS' }], ['keyup', 'S', { ctrlKey: true, shiftKey: true }],
        ['keyup', 'Control']]),
      // Ctrl shortcuts on Windows are untouched.
      winCtrl: await run(windows, [['keydown', 'Control', { ctrlKey: true }], ['keydown', 'z', { ctrlKey: true }],
        ['keyup', 'z', { ctrlKey: true }], ['keyup', 'Control']]),
    };
  }, source);
  // Covered at the Windows key, and again when Shift completes the chord.
  expect(result.winShiftS).toEqual(['hide', 'hide', 'report:capture_shortcut', 'reveal']);
  expect(result.winAlone).toEqual(['hide', 'reveal']);
  expect(result.macCmd).toEqual([]);
  expect(result.winCtrl).toEqual([]);
  expect(result.browserCapture).toEqual(['hide', 'report:capture_shortcut', 'reveal']);
});
