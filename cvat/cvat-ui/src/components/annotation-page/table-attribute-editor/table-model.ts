// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import { annotationFragment } from 'components/common/annotation-html';

export interface TableCell {
    index: number;
    text: string;
    html: string;
    header: boolean;
    rowSpan: number;
    colSpan: number;
}

export interface EditableTable {
    caption: string;
    rows: TableCell[][];
    // Holds another table inside one of its cells: its cells are edited through that inner table instead.
    nested: boolean;
}

function parseHtml(html: string): HTMLTemplateElement {
    // Parse in an inert template; never insert source HTML into the live document.
    const template = document.createElement('template');
    // Detached template contents stay inert and are never mounted in the live document.
    // eslint-disable-next-line no-unsanitized/property
    template.innerHTML = html;
    return template;
}

function cellText(node: Node): string {
    if (node.nodeType === Node.TEXT_NODE) return node.textContent || '';
    if (!(node instanceof HTMLElement)) return '';
    if (['script', 'style', 'template'].includes(node.localName)) return '';
    if (node.localName === 'br') return '\n';
    return Array.from(node.childNodes, cellText).join('');
}

export function readTables(html: string): EditableTable[] {
    const template = parseHtml(html);
    const tables = Array.from(template.content.querySelectorAll('table'));
    if (!tables.length) throw new Error(translate('Không tìm thấy bảng HTML trong thuộc tính này.'));
    const indexes = new Map(Array.from(template.content.querySelectorAll('th, td'), (cell, index) => [cell, index]));
    return tables.map((table) => ({
        caption: table.caption?.textContent || '',
        rows: Array.from(table.rows, (row) => Array.from(row.cells, (cell) => ({
            index: indexes.get(cell) as number,
            text: cellText(cell),
            html: cell.innerHTML,
            header: cell.localName === 'th',
            rowSpan: cell.rowSpan,
            colSpan: cell.colSpan,
        }))),
        nested: table.querySelector('table') !== null,
    }));
}

/** The first table whose cells can be edited directly, i.e. one that holds no other table. */
export function firstEditableTable(tables: EditableTable[]): number {
    return Math.max(0, tables.findIndex((table) => !table.nested));
}

export function updateTableCells(html: string, changes: Readonly<Record<number, string>>): string {
    const template = parseHtml(html);
    const tables = readTables(html);
    const cells = Array.from(template.content.querySelectorAll('th, td'));
    const original = new Map(tables.flatMap((table) => table.rows.flat()).map((cell) => [cell.index, cell]));
    let changed = false;
    for (const [key, value] of Object.entries(changes)) {
        const index = Number(key);
        const cell = cells[index];
        if (!cell || !original.has(index)) throw new Error(formatMessage('Ô bảng không tồn tại: {0}. Mở lại trình sửa bảng.', [String(key)]));
        if (value === original.get(index)?.html) continue;
        if (cell.querySelector('table')) {
            throw new Error(translate('Ô này chứa bảng con. Sửa ô của bảng con, hoặc sửa HTML ở chế độ Raw.'));
        }
        const content = annotationFragment(value);
        if (content.querySelector('table, tr, th, td')) {
            throw new Error(translate('Không thể dán bảng lồng vào một ô. Chỉ dán nội dung văn bản của ô.'));
        }
        // Only edited cell contents change; table structure and untouched HTML remain intact.
        cell.replaceChildren(content);
        changed = true;
    }
    return changed ? template.innerHTML : html;
}

export function validateTableAttribute(html: string): string {
    if (Array.from(html).length > 65535) {
        throw new Error(translate('Nội dung bảng vượt giới hạn 65.535 ký tự của CVAT. Rút ngắn nội dung trước khi áp dụng.'));
    }
    return html;
}
