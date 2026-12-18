import { translate } from 'i18n';
// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

export interface GridCell {
    index: number;
    row: number;
    column: number;
    height: number;
    width: number;
}
export interface TableGrid {
    cells: GridCell[];
    rows: number;
    columns: number;
}
interface ParsedGrid {
    template: HTMLTemplateElement;
    table: HTMLTableElement;
    grid: TableGrid;
    elements: Map<number, HTMLTableCellElement>;
}

function parseGrid(html: string, tableIndex: number): ParsedGrid {
    const template = document.createElement('template');
    // Detached template contents stay inert and are never mounted in the live document.
    // eslint-disable-next-line no-unsanitized/property
    template.innerHTML = html;
    const tables = Array.from(template.content.querySelectorAll('table'));
    const table = tables[tableIndex];
    if (!table) throw new Error(translate('Không xác định được bảng cần sửa.'));
    if (table.querySelector('table')) {
        // Only the outer table of a nested pair is refused; each inner table is edited on its own.
        throw new Error(translate('Bảng này chứa bảng con nên không sửa theo ô được. Chọn bảng con trong danh sách, hoặc sửa HTML ở chế độ Raw.'));
    }
    const allCells = Array.from(template.content.querySelectorAll('th, td'));
    const indexes = new Map(allCells.map((cell, index) => [cell, index]));
    const elements = new Map<number, HTMLTableCellElement>();
    const rows = Array.from(table.rows);
    if (!rows.length || rows.length > 1000) {
        throw new Error(translate('Bảng phải có từ 1 đến 1000 hàng. Bảng dài hơn thì sửa HTML ở chế độ Raw.'));
    }
    const occupied: boolean[][] = rows.map(() => []);
    const cells: GridCell[] = [];
    rows.forEach((row, r) => {
        let column = 0;
        Array.from(row.cells).forEach((cell) => {
            while (occupied[r][column]) column++;
            const sectionEnd = rows.findIndex((other, i) => i > r && other.parentElement !== row.parentElement);
            const end = sectionEnd < 0 ? rows.length : sectionEnd;
            const height = cell.rowSpan === 0 ? end - r : cell.rowSpan;
            const width = cell.colSpan;
            if (r + height > end || column + width > 200) {
                throw new Error(translate('Ô gộp vượt phạm vi nhóm hàng hoặc bảng vượt 200 cột. Kiểm tra HTML gốc.'));
            }
            for (let y = r; y < r + height; y++) {
                for (let x = column; x < column + width; x++) {
                    if (occupied[y][x]) {
                        throw new Error(translate('Các ô gộp đang chồng lên nhau. Sửa rowspan/colspan ở chế độ Raw rồi mở lại.'));
                    }
                    occupied[y][x] = true;
                }
            }
            const index = indexes.get(cell);
            if (index === undefined) throw new Error(translate('Không xác định được ô bảng.'));
            cells.push({
                index, row: r, column, height, width,
            });
            elements.set(index, cell);
            column += width;
        });
    });
    const columns = Math.max(...occupied.map((row) => row.length));
    if (!columns || occupied.some((row) => Array.from({ length: columns }, (_, x) => row[x]).some((value) => !value))) {
        throw new Error(translate('Bảng có vị trí thiếu ô. Hoàn thiện cấu trúc trong HTML gốc trước khi sửa.'));
    }
    return {
        template, table, elements, grid: { cells, rows: rows.length, columns },
    };
}

/**
 * Browsers silently cut a rowspan at the end of its row group and leave missing cells blank, so a prelabel
 * that over-counts rows or drops trailing cells still renders correctly. Apply the same reading to the markup
 * so the structure editor can open it: trim the spans and fill the blank positions with empty cells.
 */
export function repairTableSpans(html: string): { html: string; trimmed: number; padded: number } {
    const template = document.createElement('template');
    // eslint-disable-next-line no-unsanitized/property
    template.innerHTML = html;
    let trimmed = 0;
    let padded = 0;
    Array.from(template.content.querySelectorAll('table')).forEach((table) => {
        if (table.querySelector('table')) return;
        const rows = Array.from(table.rows);
        const occupied: boolean[][] = rows.map(() => []);
        rows.forEach((row, r) => {
            const sectionEnd = rows.findIndex((other, i) => i > r && other.parentElement !== row.parentElement);
            const remaining = (sectionEnd < 0 ? rows.length : sectionEnd) - r;
            let column = 0;
            Array.from(row.cells).forEach((cell) => {
                if (cell.rowSpan > remaining) {
                    cell.setAttribute('rowspan', String(remaining));
                    trimmed++;
                }
                while (occupied[r][column]) column++;
                const height = cell.rowSpan === 0 ? remaining : cell.rowSpan;
                for (let y = r; y < r + height; y++) {
                    for (let x = column; x < column + cell.colSpan; x++) occupied[y][x] = true;
                }
                column += cell.colSpan;
            });
        });
        const columns = Math.max(0, ...occupied.map((row) => row.length));
        if (columns > 200) return;
        rows.forEach((row, r) => {
            // Cells flow into the first free position, so appending fills every blank one in order.
            const blank = Array.from({ length: columns }, (_, x) => occupied[r][x]).filter((value) => !value).length;
            const tag = row.parentElement?.tagName === 'THEAD' ? 'th' : 'td';
            for (let i = 0; i < blank; i++) row.append(template.ownerDocument.createElement(tag));
            padded += blank;
        });
    });
    return trimmed || padded ? { html: template.innerHTML, trimmed, padded } : { html, trimmed, padded };
}

export function tableGrid(html: string, tableIndex: number): TableGrid {
    return parseGrid(html, tableIndex).grid;
}

function element(parsed: ParsedGrid, cell: GridCell): HTMLTableCellElement {
    const result = parsed.elements.get(cell.index);
    if (!result) throw new Error(translate('Ô đã thay đổi. Chọn lại ô cần sửa.'));
    return result;
}

function finish(parsed: ParsedGrid, tableIndex: number): string {
    const html = parsed.template.innerHTML;
    tableGrid(html, tableIndex);
    return html;
}

function insertCell(parsed: ParsedGrid, row: number, column: number, cell: HTMLTableCellElement): void {
    const following = parsed.grid.cells.find((entry) => entry.row === row && entry.column > column);
    parsed.table.rows[row].insertBefore(cell, following ? element(parsed, following) : null);
}

export function insertTableRow(html: string, tableIndex: number, at: number): string {
    const parsed = parseGrid(html, tableIndex);
    if (at < 0 || at > parsed.grid.rows) throw new Error(translate('Vị trí chèn hàng không hợp lệ.'));
    const reference = parsed.table.rows[Math.min(at, parsed.grid.rows - 1)];
    const crossing = parsed.grid.cells.filter((cell) => cell.row < at && cell.row + cell.height > at &&
        element(parsed, cell).parentElement?.parentElement === reference.parentElement);
    crossing.forEach((cell) => { element(parsed, cell).rowSpan = cell.height + 1; });
    // Normalize open-ended rowspans so insertion has explicit, predictable coverage.
    parsed.grid.cells.filter((cell) => element(parsed, cell).rowSpan === 0).forEach((cell) => {
        element(parsed, cell).rowSpan = cell.height;
    });
    const row = document.createElement('tr');
    reference.parentElement?.insertBefore(row, at === parsed.grid.rows ? reference.nextSibling : reference);
    for (let column = 0; column < parsed.grid.columns; column++) {
        if (!crossing.some((cell) => cell.column <= column && cell.column + cell.width > column)) {
            row.appendChild(document.createElement(reference.parentElement?.localName === 'thead' ? 'th' : 'td'));
        }
    }
    return finish(parsed, tableIndex);
}

export function deleteTableRow(html: string, tableIndex: number, at: number): string {
    const parsed = parseGrid(html, tableIndex);
    if (parsed.grid.rows === 1) throw new Error(translate('Không thể xóa hàng cuối cùng. Có thể xóa nội dung ô.'));
    if (at < 0 || at >= parsed.grid.rows) throw new Error(translate('Hàng cần xóa không tồn tại.'));
    parsed.grid.cells.forEach((cell) => {
        if (cell.row < at && cell.row + cell.height > at) element(parsed, cell).rowSpan = cell.height - 1;
        if (cell.row === at && cell.height > 1) {
            const node = element(parsed, cell);
            node.rowSpan = cell.height - 1;
            insertCell(parsed, at + 1, cell.column, node);
        }
    });
    parsed.table.deleteRow(at);
    return finish(parsed, tableIndex);
}

export function insertTableColumn(html: string, tableIndex: number, at: number): string {
    const parsed = parseGrid(html, tableIndex);
    if (at < 0 || at > parsed.grid.columns) throw new Error(translate('Vị trí chèn cột không hợp lệ.'));
    const crossing = parsed.grid.cells.filter((cell) => cell.column < at && cell.column + cell.width > at);
    crossing.forEach((cell) => { element(parsed, cell).colSpan = cell.width + 1; });
    for (let row = 0; row < parsed.grid.rows; row++) {
        if (!crossing.some((cell) => cell.row <= row && cell.row + cell.height > row)) {
            const reference = parsed.grid.cells.find((cell) => cell.row === row);
            const newCell = document.createElement(reference && element(parsed, reference).localName === 'th' ?
                'th' : 'td');
            // Insertion occurs before the existing cell at the boundary.
            const following = parsed.grid.cells.find((cell) => cell.row === row && cell.column >= at);
            parsed.table.rows[row].insertBefore(newCell, following ? element(parsed, following) : null);
        }
    }
    return finish(parsed, tableIndex);
}

export function deleteTableColumn(html: string, tableIndex: number, at: number): string {
    const parsed = parseGrid(html, tableIndex);
    if (parsed.grid.columns === 1) throw new Error(translate('Không thể xóa cột cuối cùng. Có thể xóa nội dung ô.'));
    if (at < 0 || at >= parsed.grid.columns) throw new Error(translate('Cột cần xóa không tồn tại.'));
    parsed.grid.cells.filter((cell) => cell.column <= at && cell.column + cell.width > at).forEach((cell) => {
        if (cell.width > 1) element(parsed, cell).colSpan = cell.width - 1;
        else element(parsed, cell).remove();
    });
    return finish(parsed, tableIndex);
}

export function splitTableCell(html: string, tableIndex: number, index: number): string {
    const parsed = parseGrid(html, tableIndex);
    const cell = parsed.grid.cells.find((entry) => entry.index === index);
    if (!cell) throw new Error(translate('Chọn một ô để tách.'));
    const node = element(parsed, cell);
    node.removeAttribute('rowspan'); node.removeAttribute('colspan');
    for (let { row } = cell; row < cell.row + cell.height; row++) {
        for (let { column } = cell; column < cell.column + cell.width; column++) {
            if (row !== cell.row || column !== cell.column) {
                insertCell(parsed, row, column, document.createElement(node.localName === 'th' ? 'th' : 'td'));
            }
        }
    }
    return finish(parsed, tableIndex);
}

export function mergeTableCells(html: string, tableIndex: number, selection: number[]): string {
    const parsed = parseGrid(html, tableIndex);
    const cells = parsed.grid.cells.filter((cell) => selection.includes(cell.index));
    if (cells.length < 2) throw new Error(translate('Chọn ít nhất hai ô liền nhau để gộp.'));
    const top = Math.min(...cells.map((cell) => cell.row));
    const left = Math.min(...cells.map((cell) => cell.column));
    const bottom = Math.max(...cells.map((cell) => cell.row + cell.height));
    const right = Math.max(...cells.map((cell) => cell.column + cell.width));
    if (cells.reduce((sum, cell) => sum + cell.height * cell.width, 0) !== (bottom - top) * (right - left)) {
        throw new Error(translate('Các ô được chọn phải tạo thành một hình chữ nhật đầy đủ.'));
    }
    const first = cells.find((cell) => cell.row === top && cell.column === left);
    if (!first) throw new Error(translate('Không xác định được ô đầu vùng gộp.'));
    const node = element(parsed, first);
    if (cells.some((cell) => element(parsed,
        cell).parentElement?.parentElement !== node.parentElement?.parentElement)) {
        throw new Error(translate('Không thể gộp ô giữa phần tiêu đề và thân bảng.'));
    }
    cells.filter((cell) => cell !== first).forEach((cell) => {
        const other = element(parsed, cell);
        if (other.childNodes.length) {
            if (node.childNodes.length) node.appendChild(document.createElement('br'));
            node.append(...Array.from(other.childNodes));
        }
        other.remove();
    });
    node.rowSpan = bottom - top; node.colSpan = right - left;
    return finish(parsed, tableIndex);
}

export function rectangularSelection(grid: TableGrid, first: number, last: number): number[] {
    const start = grid.cells.find((cell) => cell.index === first);
    const end = grid.cells.find((cell) => cell.index === last);
    if (!start || !end) return [last];
    const top = Math.min(start.row, end.row); const left = Math.min(start.column, end.column);
    const bottom = Math.max(start.row + start.height, end.row + end.height);
    const right = Math.max(start.column + start.width, end.column + end.width);
    return grid.cells.filter((cell) => cell.row >= top && cell.column >= left &&
        cell.row + cell.height <= bottom && cell.column + cell.width <= right).map((cell) => cell.index);
}
