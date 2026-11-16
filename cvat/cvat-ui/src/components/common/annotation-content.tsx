import React, { createElement, useMemo } from 'react';
import { annotationFragment, hasAnnotationHtml } from './annotation-html';
import './annotation-content.scss';

export { hasAnnotationHtml };

function renderContent(node: Node, key: number): React.ReactNode {
    if (node.nodeType === Node.TEXT_NODE) return node.textContent;
    if (!(node instanceof HTMLElement)) return null;
    const tag = node.localName;
    const children = Array.from(node.childNodes, (child, index) => renderContent(child, index));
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
        return Array.from(annotationFragment(content).childNodes, (node, index) => renderContent(node, index));
    }, [content]);

    return <div className='cvat-annotation-content' data-testid='annotation-content-preview'>{nodes ?? content}</div>;
}
