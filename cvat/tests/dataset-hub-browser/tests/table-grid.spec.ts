import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import { test, expect } from '@playwright/test';
import { localizedSource } from '../localized-source';

test('table structure operations preserve a rectangular grid, spans and content', async ({ page }) => {
  await page.goto('/auth/login');
  const source = localizedSource(stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-grid.ts', import.meta.url), 'utf8')));
  const results = await page.evaluate(async (code) => {
    const moduleUrl = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
    const model = await import(moduleUrl) as typeof import('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-grid');
    URL.revokeObjectURL(moduleUrl);
    const base = '<table><tbody><tr><td rowspan="2">A</td><td>B</td><td>C</td></tr><tr><td colspan="2">D</td></tr><tr><td>E</td><td>F</td><td>G</td></tr></tbody></table>';
    const dims = (html: string): number[] => { const grid = model.tableGrid(html, 0); return [grid.rows, grid.columns]; };
    const texts = (html: string): string[] => {
      const template = document.createElement('template'); template.innerHTML = html;
      return Array.from(template.content.querySelectorAll('td,th'), (cell) => cell.textContent || '');
    };
    const insertedRow = model.insertTableRow(base, 0, 1);
    const insertedColumn = model.insertTableColumn(base, 0, 2);
    const deleteAnchorRow = model.deleteTableRow(base, 0, 0);
    const deleteCoveredRow = model.deleteTableRow(base, 0, 1);
    const merged = model.mergeTableCells(base, 0, [1, 2]);
    const split = model.splitTableCell(base, 0, 0);
    const header = '<table><thead><tr><th colspan="2">Header</th></tr></thead><tbody><tr><td>A</td><td>B</td></tr></tbody></table>';
    const rejected: boolean[] = [];
    for (const operation of [() => model.mergeTableCells(base, 0, [0, 2]),
      () => model.mergeTableCells(header, 0, [0, 1, 2]),
      () => model.deleteTableRow('<table><tr><td>A</td></tr></table>', 0, 0),
      () => model.deleteTableColumn('<table><tr><td>A</td></tr></table>', 0, 0)]) {
      try { operation(); rejected.push(false); } catch { rejected.push(true); }
    }
    const openSpan = '<table><tbody><tr><td rowspan="0">A</td><td>B</td></tr><tr><td>C</td></tr></tbody></table>';
    return {
      base: dims(base), insertedRow: dims(insertedRow), insertedColumn: dims(insertedColumn),
      deleteAnchorRow: dims(deleteAnchorRow), carriedContent: texts(deleteAnchorRow).includes('A'),
      deleteCoveredRow: dims(deleteCoveredRow), deleteColumn: dims(model.deleteTableColumn(base, 0, 1)),
      merged: dims(merged), mergedText: texts(merged), split: dims(split), splitText: texts(split),
      headerInsertion: dims(model.insertTableRow(header, 0, 1)),
      appendRow: dims(model.insertTableRow(base, 0, 3)), appendColumn: dims(model.insertTableColumn(base, 0, 3)),
      zeroSpan: dims(model.insertTableRow(openSpan, 0, 1)), rejected,
    };
  }, source);
  expect(results).toEqual({ base: [3,3], insertedRow: [4,3], insertedColumn: [3,4],
    deleteAnchorRow: [2,3], carriedContent: true, deleteCoveredRow: [2,3], deleteColumn: [3,2],
    merged: [3,3], mergedText: ['A','BC','D','E','F','G'], split: [3,3], splitText: ['A','B','C','','D','E','F','G'],
    headerInsertion: [3,2], appendRow: [4,3], appendColumn: [3,4], zeroSpan: [3,2], rejected: [true,true,true,true] });
});


test('cell editing preserves identity when footer markup precedes body markup', async ({ page }) => {
  await page.goto('/auth/login');
  const source = localizedSource(stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-model.ts', import.meta.url), 'utf8')));
  const htmlSource = localizedSource(stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/common/annotation-html.ts', import.meta.url), 'utf8')));
  const result = await page.evaluate(async ({ code, htmlCode }) => {
    const htmlUrl = URL.createObjectURL(new Blob([htmlCode], { type: 'text/javascript' }));
    const url = URL.createObjectURL(new Blob([code.replace('components/common/annotation-html', htmlUrl)], { type: 'text/javascript' }));
    const model = await import(url) as typeof import('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-model');
    URL.revokeObjectURL(url);
    URL.revokeObjectURL(htmlUrl);
    const html = '<table><tfoot><tr><td>Footer</td></tr></tfoot><tbody><tr><td>Body</td></tr></tbody></table>';
    const first = model.readTables(html)[0].rows[0][0];
    const edited = model.updateTableCells(html, { [first.index]: 'Updated body' });
    const literal = model.updateTableCells('<table><tr><td>Original</td></tr></table>', { 0: '100 & <ghi chú>' });
    const literalTemplate = document.createElement('template'); literalTemplate.innerHTML = literal;
    const template = document.createElement('template'); template.innerHTML = edited;
    return { first: first.text, body: template.content.querySelector('tbody')?.textContent,
      footer: template.content.querySelector('tfoot')?.textContent, literal: literalTemplate.content.querySelector('td')?.textContent };
  }, { code: source, htmlCode: htmlSource });
  expect(result).toEqual({ first: 'Body', body: 'Updated body', footer: 'Footer', literal: '100 & <ghi chú>' });
});

test('rowspans past their row group are trimmed and short rows are filled, as the browser renders them', async ({ page }) => {
  await page.goto('/auth/login');
  const source = localizedSource(stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-grid.ts', import.meta.url), 'utf8')));
  const results = await page.evaluate(async (code) => {
    const moduleUrl = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
    const model = await import(moduleUrl) as typeof import('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-grid');
    URL.revokeObjectURL(moduleUrl);
    const refused = (html: string): boolean => { try { model.tableGrid(html, 0); return false; } catch { return true; } };
    const cells = (markup: string): string[] => {
      const template = document.createElement('template'); template.innerHTML = markup;
      return Array.from(template.content.querySelectorAll('td,th'), (cell) => `${cell.tagName}:${cell.textContent}:${cell.getAttribute('rowspan') ?? '1'}`);
    };
    // A prelabel says "Ghi chú" spans 4 rows when only 3 remain, and a header cell spans into the body.
    const overflowing = '<table><thead><tr><th rowspan="3">H</th><th>X</th></tr></thead><tbody>' +
      '<tr><td>1</td><td rowspan="4">Ghi chú</td></tr><tr><td>2</td></tr><tr><td>3</td></tr></tbody></table>';
    // The second header row and the last body row lost trailing cells.
    const short = '<table><thead><tr><th>A</th><th>B</th><th>C</th></tr><tr><th>D</th></tr></thead>' +
      '<tbody><tr><td rowspan="2">1</td><td>2</td><td>3</td></tr><tr><td>4</td></tr></tbody></table>';
    const fixedOverflow = model.repairTableSpans(overflowing);
    const fixedShort = model.repairTableSpans(short);
    const valid = '<table><tbody><tr><td rowspan="2">A</td><td>B</td></tr><tr><td>C</td></tr></tbody></table>';
    return {
      refused: [refused(overflowing), refused(short)],
      overflow: { trimmed: fixedOverflow.trimmed, padded: fixedOverflow.padded, cells: cells(fixedOverflow.html),
        grid: [model.tableGrid(fixedOverflow.html, 0).rows, model.tableGrid(fixedOverflow.html, 0).columns] },
      short: { trimmed: fixedShort.trimmed, padded: fixedShort.padded, cells: cells(fixedShort.html),
        grid: [model.tableGrid(fixedShort.html, 0).rows, model.tableGrid(fixedShort.html, 0).columns] },
      untouched: model.repairTableSpans(valid),
    };
  }, source);
  expect(results).toEqual({
    refused: [true, true],
    overflow: { trimmed: 2, padded: 0, grid: [4, 2],
      cells: ['TH:H:1', 'TH:X:1', 'TD:1:1', 'TD:Ghi chú:3', 'TD:2:1', 'TD:3:1'] },
    short: { trimmed: 0, padded: 3, grid: [4, 3],
      cells: ['TH:A:1', 'TH:B:1', 'TH:C:1', 'TH:D:1', 'TH::1', 'TH::1', 'TD:1:2', 'TD:2:1', 'TD:3:1', 'TD:4:1', 'TD::1'] },
    untouched: { html: '<table><tbody><tr><td rowspan="2">A</td><td>B</td></tr><tr><td>C</td></tr></tbody></table>',
      trimmed: 0, padded: 0 },
  });
});

test('inner tables of a nested layout are edited on their own; the outer table and its holding cell are refused', async ({ page }) => {
  await page.goto('/auth/login');
  const gridSource = localizedSource(stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-grid.ts', import.meta.url), 'utf8')));
  const source = localizedSource(stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-model.ts', import.meta.url), 'utf8')));
  const htmlSource = localizedSource(stripTypeScriptTypes(readFileSync(new URL('../../../cvat-ui/src/components/common/annotation-html.ts', import.meta.url), 'utf8')));
  const result = await page.evaluate(async ({ gridCode, code, htmlCode }) => {
    const gridUrl = URL.createObjectURL(new Blob([gridCode], { type: 'text/javascript' }));
    const htmlUrl = URL.createObjectURL(new Blob([htmlCode], { type: 'text/javascript' }));
    const url = URL.createObjectURL(new Blob([code.replace('components/common/annotation-html', htmlUrl)], { type: 'text/javascript' }));
    const grid = await import(gridUrl) as typeof import('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-grid');
    const model = await import(url) as typeof import('../../../cvat-ui/src/components/annotation-page/table-attribute-editor/table-model');
    const html = '<table><tr><td>Outer A</td><td><table><tr><td>In 1</td><td>In 2</td></tr></table></td></tr><tr><td>Outer B</td><td>Outer C</td></tr></table>';
    const tables = model.readTables(html);
    const first = model.firstEditableTable(tables);
    const refused = (action: () => unknown): boolean => { try { action(); return false; } catch { return true; } };
    const inner = grid.tableGrid(html, first);
    const edited = model.updateTableCells(html, { [tables[first].rows[0][1].index]: 'In 2 fixed' });
    const holder = tables[0].rows[0].find((cell) => cell.html.includes('<table'));
    const widened = grid.insertTableColumn(html, first, 2);
    return {
      nested: tables.map((table) => table.nested), first, inner: [inner.rows, inner.columns],
      outerRefused: refused(() => grid.tableGrid(html, 0)),
      holderRefused: refused(() => model.updateTableCells(html, { [holder!.index]: 'x' })),
      editedTexts: model.readTables(edited)[first].rows[0].map((cell) => cell.text),
      outerKept: model.readTables(edited)[0].rows[1].map((cell) => cell.text),
      widened: [grid.tableGrid(widened, first).columns, model.readTables(widened)[0].rows[0].length],
    };
  }, { gridCode: gridSource, code: source, htmlCode: htmlSource });
  expect(result).toEqual({ nested: [true, false], first: 1, inner: [1, 2], outerRefused: true, holderRefused: true,
    editedTexts: ['In 1', 'In 2 fixed'], outerKept: ['Outer B', 'Outer C'], widened: [3, 2] });
});
