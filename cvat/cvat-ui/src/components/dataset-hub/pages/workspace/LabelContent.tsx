import AnnotationContent from "components/common/annotation-content";
import type { JsonValue } from "../../api/types";

export default function LabelContent({ data }: { data: { [key: string]: JsonValue } }): JSX.Element {
  const content = typeof data.text === "string" ? data.text : typeof data.content === "string" ? data.content : null;
  const table = content !== null && /<table[\s>]/i.test(content);

  return <div className="hub-label-content">
    {table && content !== null ? <>
      <div className="hub-label-content-heading">Nội dung bảng</div>
      <div className="hub-label-table" data-testid="image-label-table" role="region" aria-label="Nội dung nhãn bảng" tabIndex={0}><AnnotationContent content={content} /></div>
    </> : content && <div className="hub-label-text" data-testid="image-label-text"><AnnotationContent content={content} /></div>}
    <details><summary data-testid="image-label-source-toggle">Dữ liệu nhãn gốc</summary>
      <pre data-testid="image-label-source">{JSON.stringify(data, null, 2)}</pre>
    </details>
  </div>;
}
