// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

// Attribute values (OCR content in particular) are often stored as HTML. The canvas label is plain
// SVG text, so it shows what the rendered view shows - the visible words with line and cell breaks -
// instead of raw markup, and keeps the label short enough not to cover the image.

export const CONTENT_ATTRIBUTE = 'content';
export const MAX_LINE_LENGTH = 60;
export const MAX_LINES = 6;

const BLOCKS = new Set([
    'p', 'div', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'pre',
    'table', 'thead', 'tbody', 'tfoot', 'ul', 'ol', 'section', 'article', 'caption', 'hr',
]);

const MARKUP = /<\/?[a-z][^>]*>|&(?:[a-z]+|#\d+|#x[\da-f]+);/i;

function htmlToText(value: string): string {
    const parsed = new DOMParser().parseFromString(value, 'text/html');
    let text = '';
    const walk = (node: Node): void => {
        if (node.nodeType === Node.TEXT_NODE) {
            text += (node.textContent || '').replace(/\s+/g, ' ');
            return;
        }
        if (!(node instanceof Element)) return;
        const tag = node.localName;
        if (tag === 'script' || tag === 'style') return;
        if (tag === 'br') {
            text += '\n';
            return;
        }
        if (tag === 'li') text += '\n• ';
        node.childNodes.forEach(walk);
        if ((tag === 'td' || tag === 'th') && node.nextElementSibling) text += ' | ';
        if (BLOCKS.has(tag)) text += '\n';
    };
    parsed.body.childNodes.forEach(walk);
    return text;
}

function wrap(line: string): string[] {
    const lines: string[] = [];
    let current = '';
    for (const word of line.split(' ')) {
        if (current && current.length + 1 + word.length > MAX_LINE_LENGTH) {
            lines.push(current);
            current = '';
        }
        current = current ? `${current} ${word}` : word;
        while (current.length > MAX_LINE_LENGTH) {
            lines.push(current.slice(0, MAX_LINE_LENGTH));
            current = current.slice(MAX_LINE_LENGTH);
        }
    }
    if (current) lines.push(current);
    return lines;
}

/** The visible text of an attribute value: HTML rendered to lines (cells joined with " | "), blank lines dropped. */
export function attributeDisplayText(value: string): string {
    const text = MARKUP.test(value) ? htmlToText(value) : value;
    return text.split('\n')
        .map((line) => line.replace(/[ \t]+/g, ' ').trim())
        .filter((line) => line.length > 0)
        .join('\n');
}

/** Lines to draw for an attribute value: rendered text, wrapped, at most MAX_LINES, ending with "…" if cut. */
export function attributeDisplayLines(value: string): string[] {
    const text = attributeDisplayText(value);
    const lines = text ? text.split('\n').flatMap(wrap) : [];
    if (lines.length <= MAX_LINES) return lines.length ? lines : [''];
    const kept = lines.slice(0, MAX_LINES);
    kept[MAX_LINES - 1] = `${kept[MAX_LINES - 1].slice(0, MAX_LINE_LENGTH - 1)}…`;
    return kept;
}
