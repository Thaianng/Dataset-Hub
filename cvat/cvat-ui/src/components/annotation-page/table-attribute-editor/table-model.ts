// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

import { annotationHtml } from 'components/common/annotation-html';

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
    if (!tables.length) throw new Error('Không tìm thấy bảng HTML trong thuộc tính này.');
    if (tables.some((table) => table.querySelector('table'))) {
        throw new Error('Bảng lồng nhau chưa hỗ trợ sửa theo ô. Hãy sửa trong ô HTML gốc.');
    }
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
    }));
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
        if (!cell || !original.has(index)) throw new Error(`Ô bảng không tồn tại: ${key}. Mở lại trình sửa bảng.`);
        if (value === original.get(index)?.html) continue;
        const content = parseHtml(annotationHtml(value));
        if (content.content.querySelector('table, tr, th, td')) {
            throw new Error('Không thể dán bảng lồng vào một ô. Chỉ dán nội dung văn bản của ô.');
        }
        // Only edited cell contents change; table structure and untouched HTML remain intact.
        cell.replaceChildren(content.content);
        changed = true;
    }
    return changed ? template.innerHTML : html;
}

export function validateTableAttribute(html: string): string {
    if (Array.from(html).length > 65535) {
        throw new Error('Nội dung bảng vượt giới hạn 65.535 ký tự của CVAT. Rút ngắn nội dung trước khi áp dụng.');
    }
    return html;
}
