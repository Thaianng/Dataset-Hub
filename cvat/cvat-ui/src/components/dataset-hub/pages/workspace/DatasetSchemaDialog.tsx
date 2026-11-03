import { useEffect, useRef, useState } from "react";
import {
  Alert, Button, Modal, Select, Spin, message,
} from "antd";
import { DownloadOutlined, UploadOutlined } from "@ant-design/icons";
import { applyWorkspaceUpdate, getDatasetKieSchemas, getWorkingState } from "../../api/client";
import type { JsonValue, WorkingState } from "../../api/types";
import { uuid4 } from "../../uuid";
import { isRecord } from "./labelObjects";
import { schemaTree, storedSchema } from "./kie";
import { schemaRows } from "./KieFields";

interface Catalog {
  default?: JsonValue;
  schemas: { [key: string]: JsonValue };
}

function catalog(value: JsonValue): Catalog {
  if (Array.isArray(value)) return catalog({ fields: value });
  if (!isRecord(value)) throw new Error("Schema phải là JSON object hoặc danh sách trường.");
  if ("fields" in value) return catalog({ default: value, schemas: {} });
  const entries = value.schemas ?? {};
  if (!isRecord(entries)) throw new Error("schemas phải chứa các schema theo schema_id.");
  const schemas = { ...(value.default ? { default: value.default } : {}), schemas: entries };
  const all = [...(schemas.default ? [schemas.default] : []), ...Object.values(entries)];
  if (!all.length || !all.every((entry) => (storedSchema(entry)?.length ?? 0) > 0)) {
    throw new Error("Mỗi schema cần fields với key và type hợp lệ.");
  }
  return schemas;
}

const TEMPLATE = { fields: [{ key: "ho_ten", type: "string", description: "Họ và tên" }] };

export default function DatasetSchemaDialog({ datasetId, onClose, onUpdated }: {
  datasetId: string; onClose: () => void; onUpdated: () => void;
}): JSX.Element {
  const input = useRef<HTMLInputElement>(null);
  const [state, setState] = useState<WorkingState | null>(null);
  const [saved, setSaved] = useState<Catalog | null>(null);
  const [selected, setSelected] = useState<Catalog | null>(null);
  const [filename, setFilename] = useState("");
  const [activeSchema, setActiveSchema] = useState(0);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    Promise.all([getDatasetKieSchemas(datasetId, controller.signal), getWorkingState(datasetId)]).then(
      ([schemas, working]) => {
        if (active) { setSaved(schemas === null ? null : catalog(schemas)); setState(working); }
      },
    ).catch((reason) => { if (active) setError(String(reason)); });
    return () => { active = false; controller.abort(); };
  }, [datasetId]);
  async function choose(file: File): Promise<void> {
    setError(null); setSelected(null); setFilename("");
    try {
      if (file.size > 1024 * 1024) throw new Error("Schema tối đa 1 MB.");
      const value: JsonValue = JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
      setSelected(catalog(value)); setFilename(file.name); setActiveSchema(0); setCollapsed(new Set());
    } catch (reason) { setError(String(reason)); }
  }
  async function submit(): Promise<void> {
    if (!state || !selected) return;
    setBusy(true); setError(null);
    try {
      await applyWorkspaceUpdate(datasetId, {
        update_id: uuid4(),
        expected_generation: state.generation,
        remove_hashes: [],
        annotation_set_ids: [],
        kie_schemas: { ...selected },
      });
      message.success("Đã lưu schema KIE"); onUpdated();
    } catch (reason) {
      setError(String(reason));
      try { setState(await getWorkingState(datasetId)); } catch (refreshError) {
        setError(`${String(reason)}. ${String(refreshError)}`);
      }
    } finally { setBusy(false); }
  }
  const current = selected ?? saved;
  const entries = current ? [
    ...(current.default ? [{ name: "Dùng chung", schema: current.default }] : []),
    ...Object.entries(current.schemas).map(([name, schema]) => ({ name, schema })),
  ] : [];
  const fields = entries[activeSchema] ? storedSchema(entries[activeSchema].schema) : null;
  return <Modal open width={780} title="Schema KIE" className="hub-dataset-schema-dialog" getContainer={false}
    data-testid="dataset-schema-dialog" onCancel={onClose} closable={!busy} maskClosable={!busy}
    footer={<><Button onClick={onClose} disabled={busy}>Đóng</Button><Button type="primary" loading={busy}
      disabled={!selected || !state || !!state.reverting_to} data-testid="dataset-schema-apply"
      onClick={() => { void submit(); }}>Áp dụng cho dataset</Button></>}>
    {!state && !error && <Spin />}
    <div className="hub-dataset-schema-tools">
      <Button icon={<UploadOutlined />} disabled={!state || busy || !!state.reverting_to}
        data-testid="dataset-schema-upload" onClick={() => input.current?.click()}>Upload JSON</Button>
      <input ref={input} hidden type="file" accept=".json,application/json" data-testid="dataset-schema-file"
        disabled={busy} onChange={(event) => {
          const element = event.currentTarget;
          const file = element.files?.[0];
          if (file) void choose(file);
          element.value = "";
        }} />
      <Button type="text" icon={<DownloadOutlined />} download={current ? "kie-schemas.json" : "kie-schema.json"}
        href={`data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(current ?? TEMPLATE, null, 2))}`}
        data-testid="dataset-schema-download">{current ? "Tải schema" : "File mẫu"}</Button>
      {filename && <small title={filename}>{filename}</small>}
    </div>
    {error && <Alert type="error" showIcon message="Chưa lưu schema" description={error}
      data-testid="dataset-schema-error" />}
    {state?.reverting_to && <Alert type="warning" showIcon message="Hoàn tất cập nhật đang dở trước khi đổi schema." />}
    {entries.length > 0 ? <>
      <div className="hub-dataset-schema-heading">
        <Select value={activeSchema} aria-label="Schema biểu mẫu" data-testid="dataset-schema-select"
          options={entries.map((entry, value) => ({ label: entry.name, value }))}
          onChange={(value) => { setActiveSchema(value); setCollapsed(new Set()); }} />
        <small>{entries.length} schema · {fields?.length ?? 0} trường</small>
      </div>
      <div className="hub-dataset-schema-preview" data-testid="dataset-schema-preview">
        <table className="hub-kie-schema"><thead><tr><th>Trường</th><th>Kiểu</th><th>Mô tả</th></tr></thead>
          <tbody>{schemaRows(schemaTree(fields ?? [], ""), 0, collapsed, (path) => setCollapsed(
            (previous) => new Set(previous.has(path) ? [...previous].filter((key) => key !== path) :
              [...previous, path]),
          ))}</tbody></table>
      </div>
    </> : state && <div className="hub-dataset-schema-empty"><UploadOutlined />
      <strong>Thêm schema đầu tiên</strong><span>JSON dùng chung hoặc danh mục theo schema_id</span></div>}
    <p className="hub-dataset-schema-scope">Áp dụng cho nhãn KIE hiện tại và những lần upload sau.</p>
  </Modal>;
}
