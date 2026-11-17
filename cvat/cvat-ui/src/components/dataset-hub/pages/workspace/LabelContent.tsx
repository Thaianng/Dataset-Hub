import { translate } from "i18n";
import AnnotationContent from "components/common/annotation-content";
import type { JsonValue } from "../../api/types";

export function LabelValue({ data }: { data: { [key: string]: JsonValue } }): JSX.Element | null {
  const content = typeof data.text === "string" ? data.text : typeof data.content === "string" ? data.content : null;
  if (content === null) return null;
  const table = /<table[\s>]/i.test(content);

  return <div className="hub-label-content">
    {table ? <>
      <div className="hub-label-content-heading">{translate("Nội dung bảng")}</div>
      <div className="hub-label-table" data-testid="image-label-table" role="region" aria-label={translate("Nội dung nhãn bảng")} tabIndex={0}><AnnotationContent content={content} /></div>
    </> : <div className="hub-label-text" data-testid="image-label-text"><AnnotationContent content={content} /></div>}
  </div>;
}

export default function LabelContent({ data }: { data: { [key: string]: JsonValue } }): JSX.Element {
  return <div className="hub-label-content">
    <LabelValue data={data} />
    <details><summary data-testid="image-label-source-toggle">{translate("Dữ liệu nhãn gốc")}</summary>
      <pre data-testid="image-label-source">{JSON.stringify(data, null, 2)}</pre>
    </details>
  </div>;
}
