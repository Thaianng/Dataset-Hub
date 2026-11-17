import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { Segmented } from "antd";
import type { ImageLabels, JsonValue } from "../../api/types";
import { isRecord } from "./labelObjects";
import KieFields from "./KieFields";
import { storedSchema } from "./kie";
import "./data-workspace.css";

export interface DocumentAnswer {
  id: string;
  pages: number;
  fields: { [key: string]: JsonValue };
  schema: JsonValue;
}

export function documentAnswers(labels: ImageLabels[], documentId: string | null): DocumentAnswer[] {
  return labels.flatMap((entry) => {
    if (!isRecord(entry.label) || !Array.isArray(entry.label.annotations)) return [];
    return entry.label.annotations.flatMap((annotation): DocumentAnswer[] => {
      if (!isRecord(annotation) || annotation.document_scope === undefined ||
          annotation.document_scope === null) return [];
      const scope = annotation.document_scope;
      if (!isRecord(scope) || typeof scope.document_id !== "string" || !Array.isArray(scope.image_ids) ||
          !scope.image_ids.every((value) => typeof value === "number" && Number.isInteger(value)) ||
          typeof annotation.text !== "string") {
        throw new Error(formatMessage("Nhãn cấp tài liệu không hợp lệ: annotation_set_id={0}.", [String(entry.annotation_set_id)]));
      }
      if (documentId !== null && scope.document_id !== documentId) return [];
      const fields: JsonValue = JSON.parse(annotation.text);
      if (!isRecord(fields)) throw new Error(formatMessage("Đáp án tài liệu phải là JSON object: {0}.", [String(scope.document_id)]));
      const schema = annotation.kie_schema ?? null;
      if (schema !== null && storedSchema(schema) === null) {
        throw new Error(formatMessage("Schema KIE không hợp lệ: document_id={0}.", [String(scope.document_id)]));
      }
      return [{
        id: `${entry.annotation_set_id}-${annotation.id}`,
        pages: scope.image_ids.length,
        fields,
        schema,
      }];
    });
  });
}

export default function DocumentKie({ answers }: {
  answers: DocumentAnswer[];
}): JSX.Element | null {
  const [view, setView] = useState("rendered");
  if (!answers.length) return null;
  return <section className="hub-document-kie" data-testid="document-kie-context">
    <div className="hub-document-kie-heading"><strong>{translate("KIE · Tài liệu")}</strong>
      <Segmented className="cvat-annotation-view-switch" size="small" value={view}
        aria-label={translate("Cách hiển thị đáp án tài liệu")} options={[
          { value: "rendered", label: translate("Hiển thị") }, { value: "raw", label: translate("Raw") },
        ]} onChange={(value) => setView(String(value))} />
    </div>
    {answers.map((answer) => <div key={answer.id} className="hub-document-kie-answer">
      <div className="hub-document-kie-heading"><small>{answer.pages}{` ${translate("trang")}`}</small></div>
      <KieFields fields={answer.fields} schema={answer.schema} raw={view === "raw"} />
    </div>)}
  </section>;
}
