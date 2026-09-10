import { createElement, useMemo } from "react";
import type { ReactNode } from "react";
import type { JsonValue } from "../../api/types";

const textTags = new Set(["p", "span", "div", "br", "strong", "b", "em", "i", "u", "sub", "sup"]);
const tableTags = new Set(["table", "caption", "thead", "tbody", "tfoot", "tr", "th", "td"]);
const excludedTags = new Set(["script", "style", "iframe", "object", "embed", "svg", "math", "template"]);

function renderContent(node: Node, key: number): ReactNode {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent;
  if (!(node instanceof HTMLElement)) return null;
  const tag = node.localName;
  if (excludedTags.has(tag)) return null;
  const children = Array.from(node.childNodes, (child, index) => renderContent(child, index));
  if (!textTags.has(tag) && !tableTags.has(tag)) return children;
  if (tag === "br") return <br key={key} />;
  if (node instanceof HTMLTableCellElement) {
    return createElement(tag, { key, rowSpan: node.rowSpan, colSpan: node.colSpan }, children);
  }
  return createElement(tag, { key }, children);
}

export default function LabelContent({ data }: { data: { [key: string]: JsonValue } }): JSX.Element {
  const content = typeof data.text === "string" ? data.text : typeof data.content === "string" ? data.content : null;
  const table = useMemo(() => {
    if (!content || !/<table[\s>]/i.test(content)) return null;
    // Template contents stay inert. Only allowlisted React elements are rendered;
    // source attributes, URLs, event handlers and styles never enter the live DOM.
    const template = document.createElement("template");
    template.innerHTML = content;
    if (!template.content.querySelector("table")) return null;
    return Array.from(template.content.childNodes, (node, index) => renderContent(node, index));
  }, [content]);

  return <div className="hub-label-content">
    {table ? <>
      <div className="hub-label-content-heading">Nội dung bảng</div>
      <div className="hub-label-table" data-testid="image-label-table" role="region" aria-label="Nội dung nhãn bảng" tabIndex={0}>{table}</div>
    </> : content && <div className="hub-label-text" data-testid="image-label-text">{content}</div>}
    <details><summary data-testid="image-label-source-toggle">Dữ liệu nhãn gốc</summary>
      <pre data-testid="image-label-source">{JSON.stringify(data, null, 2)}</pre>
    </details>
  </div>;
}
