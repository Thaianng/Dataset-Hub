import { formatMessage, translate } from "i18n";
import { useState } from "react";
import type { TaskInfo } from "../api/types";
import { getLabelTemplate } from "../api/client";
import "./task-cards.css";

export default function AnnotationGuide({ task }: { task: TaskInfo }): JSX.Element {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const contract = task.annotation_contract;
  async function download(): Promise<void> {
    setBusy(true); setError(null);
    try {
      const blob = await getLabelTemplate(task.task);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const extensions: Record<string, string> = {
        coco: "json", jsonl: "jsonl", parquet: "parquet", "mask-png": "png",
      };
      const extension = extensions[contract.example_format];
      if (!extension) throw new Error(formatMessage("Chưa có tên file mẫu cho {0}", [String(contract.example_format)]));
      link.href = url; link.download = contract.example_format === "mask-png" ? "image.png" :
        `${task.task}.${extension}`;
      link.click(); URL.revokeObjectURL(url);
    } catch (reason) { setError(String(reason)); } finally { setBusy(false); }
  }
  return <section className="annotation-guide" data-testid="annotation-guide" aria-label={formatMessage("Chuẩn nhãn {0}", [String(task.label)])}>
    <header><div><strong>{`${translate("Mẫu nhãn ·")} `}{task.label}</strong></div>
      <button type="button" className="btn" data-testid="label-template-download" disabled={busy} onClick={() => {
        void download();
      }}>{busy ? translate("Đang tải…") : formatMessage("Tải mẫu {0}", [String(contract.example_format.toUpperCase())])}</button></header>
    <details><summary>{translate("Định dạng và quy tắc")}</summary><p>{contract.description}</p>
      <p className="annotation-support">{contract.limitations}</p><pre data-testid="label-template-example">{
        JSON.stringify(contract.example, null, 2)}</pre><ul>{contract.rules.map((rule) => <li key={rule}>{rule}</li>)}
      </ul></details>
    <details><summary>{translate("Schema để kiểm tra tự động")}</summary><pre>{JSON.stringify(contract.schema, null, 2)}</pre></
      details>
    {error && <p role="alert" className="note error">{error}</p>}
  </section>;
}
