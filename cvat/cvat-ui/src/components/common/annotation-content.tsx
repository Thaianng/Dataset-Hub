import React, { createElement, useMemo } from 'react';
import './annotation-content.scss';

const contentTags = new Set([
    'p', 'span', 'div', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'del', 'sub', 'sup', 'small', 'mark',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'dl', 'dt', 'dd', 'blockquote', 'pre', 'code', 'hr',
    'table', 'caption', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td',
]);
const excludedTags = new Set([
    'script', 'style', 'iframe', 'object', 'embed', 'svg', 'math', 'template', 'head', 'title', 'noscript',
]);

export function hasAnnotationHtml(content: string): boolean {
    for (const match of content.matchAll(/<([a-z][a-z0-9]*)\b[^>]*>/gi)) {
        if (contentTags.has(match[1].toLowerCase())) return true;
    }
    return false;
}

function renderContent(node: Node, key: number): React.ReactNode {
    if (node.nodeType === Node.TEXT_NODE) return node.textContent;
    if (!(node instanceof HTMLElement) || excludedTags.has(node.localName)) return null;
    const tag = node.localName;
    const children = Array.from(node.childNodes, (child, index) => renderContent(child, index));
    if (!contentTags.has(tag)) return children;
    if (tag === 'br' || tag === 'hr') return createElement(tag, { key });
    if (node instanceof HTMLTableCellElement) {
        return createElement(tag, { key, rowSpan: node.rowSpan, colSpan: node.colSpan }, children);
    }
    if (node instanceof HTMLOListElement) return createElement(tag, { key, start: node.start }, children);
    return createElement(tag, { key }, children);
}

export default function AnnotationContent({ content }: { content: string }): JSX.Element {
    const nodes = useMemo(() => {
        if (!hasAnnotationHtml(content)) return null;
        // Template contents stay inert. Only allowlisted React elements and numeric
        // table/list attributes enter the live DOM; source URLs, styles and events do not.
        const template = document.createElement('template');
        // eslint-disable-next-line no-unsanitized/property -- Only allowlisted React nodes reach the live DOM.
        template.innerHTML = content;
        return Array.from(template.content.childNodes, (node, index) => renderContent(node, index));
    }, [content]);

    return <div className='cvat-annotation-content' data-testid='annotation-content-preview'>{nodes ?? content}</div>;
}
