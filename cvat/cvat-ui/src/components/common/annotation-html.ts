const contentTags = new Set([
    'p', 'span', 'div', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'del', 'sub', 'sup', 'small', 'mark',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'dl', 'dt', 'dd', 'blockquote', 'pre', 'code', 'hr',
    'table', 'caption', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td',
]);
const excludedTags = new Set([
    'script', 'style', 'iframe', 'object', 'embed', 'svg', 'math', 'template', 'head', 'title', 'noscript',
]);

export function hasAnnotationHtml(content: string): boolean {
    return Array.from(content.matchAll(/<([a-z][a-z0-9]*)\b[^>]*>/gi))
        .some((match) => contentTags.has(match[1].toLowerCase()));
}

function safeNode(node: Node): Node {
    if (node.nodeType === Node.TEXT_NODE) return document.createTextNode(node.textContent || '');
    const fragment = document.createDocumentFragment();
    if (!(node instanceof HTMLElement) || excludedTags.has(node.localName)) return fragment;
    const children = Array.from(node.childNodes, safeNode);
    if (!contentTags.has(node.localName)) {
        fragment.append(...children);
        return fragment;
    }
    const result = document.createElement(node.localName);
    if (node instanceof HTMLTableCellElement) {
        result.setAttribute('rowspan', String(node.rowSpan));
        result.setAttribute('colspan', String(node.colSpan));
    }
    if (node instanceof HTMLOListElement) result.setAttribute('start', String(node.start));
    result.append(...children);
    return result;
}

function safeFragment(html: string): DocumentFragment {
    const fragment = document.createDocumentFragment();
    const template = document.createElement('template');
    // Inert parsing only; the allowlisted copy is the only content mounted in the editor.
    // eslint-disable-next-line no-unsanitized/property
    template.innerHTML = html;
    fragment.append(...Array.from(template.content.childNodes, safeNode));
    return fragment;
}

export function annotationFragment(content: string): DocumentFragment {
    if (hasAnnotationHtml(content)) return safeFragment(content);
    const fragment = document.createDocumentFragment();
    fragment.append(document.createTextNode(content));
    return fragment;
}

export function annotationHtml(content: string): string {
    const template = document.createElement('template');
    template.content.append(safeFragment(content));
    return template.innerHTML;
}

export function annotationTextHtml(content: string): string {
    const template = document.createElement('template');
    template.content.append(document.createTextNode(content));
    return template.innerHTML;
}
