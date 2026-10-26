import React, { createElement, useMemo } from 'react';
import katex from 'katex';
import 'katex/dist/katex.min.css';
import './annotation-content.scss';

const contentTags = new Set([
    'p', 'span', 'div', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'del', 'sub', 'sup', 'small', 'mark',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'dl', 'dt', 'dd', 'blockquote', 'pre', 'code', 'hr',
    'table', 'caption', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td',
]);
const excludedTags = new Set([
    'script', 'style', 'iframe', 'object', 'embed', 'svg', 'template', 'head', 'title', 'noscript',
]);

export function hasAnnotationHtml(content: string): boolean {
    for (const match of content.matchAll(/<([a-z][a-z0-9]*)\b[^>]*>/gi)) {
        const tag = match[1].toLowerCase();
        if (contentTags.has(tag) || tag === 'math') return true;
    }
    return false;
}

/**
 * Parsing models write formulas as <math>LaTeX</math> (display="block" for a standalone line). As MathML the browser
 * draws LaTeX as an empty box, so the TeX is typeset with KaTeX instead; TeX it cannot read stays visible as source.
 */
function renderMath(node: Element, key: number): React.ReactNode {
    const tex = (node.textContent ?? '').trim();
    const displayMode = /^block$/i.test(node.getAttribute('display') ?? '');
    const html = katex.renderToString(tex, { displayMode, throwOnError: false, trust: false, strict: 'ignore' });
    return createElement('span', {
        key, className: `cvat-annotation-math${displayMode ? ' block' : ''}`, dangerouslySetInnerHTML: { __html: html },
    });
}

function renderContent(node: Node, key: number): React.ReactNode {
    if (node.nodeType === Node.TEXT_NODE) return node.textContent;
    if (!(node instanceof Element) || excludedTags.has(node.localName)) return null;
    if (node.localName === 'math') return renderMath(node, key);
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
        template.innerHTML = content;
        return Array.from(template.content.childNodes, (node, index) => renderContent(node, index));
    }, [content]);

    return <div className='cvat-annotation-content' data-testid='annotation-content-preview'>{nodes ?? content}</div>;
}
