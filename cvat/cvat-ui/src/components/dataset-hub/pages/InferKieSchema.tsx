import { useEffect, useMemo, useState } from "react";
import type { CSSProperties } from "react";
import { Alert, Button, Input, Select, Tooltip } from "antd";
import { DeleteOutlined, PlusOutlined, SubnodeOutlined } from "@ant-design/icons";
import { previewKiePrompt } from "../api/client";
import type { KieFieldSpec, KieFieldType } from "../api/client";

const TYPES: KieFieldType[] = ["string", "boolean", "list", "object", "table"];
const MAX_DEPTH = 3;
const STORAGE_KEY = "dh-infer-kie-fields";

/** A row of the editor: like KieFieldSpec, with an id for React and children kept while the type is still a leaf. */
export type KieDraft = { id: number; key: string; type: KieFieldType; description: string; fields: KieDraft[] };

let nextId = 1;
export function draft(field: Partial<KieFieldSpec> = {}): KieDraft {
  return { id: nextId++, key: field.key ?? "", type: field.type ?? "string", description: field.description ?? "",
    fields: (field.fields ?? []).map(draft) };
}

// Quick starts in the same style as the training data: noun-phrase names, descriptions say what the field means
// (format, scope), never where it sits on the page.
export const KIE_TEMPLATES: Record<string, { label: string; fields: KieFieldSpec[] }> = {
  invoice: { label: "Hoá đơn GTGT", fields: [
    { key: "Số hoá đơn", type: "string", description: "Số in trên hoá đơn" },
    { key: "Ký hiệu", type: "string", description: "Ký hiệu mẫu hoá đơn, giữ nguyên dạng in" },
    { key: "Ngày lập", type: "string", description: "Ngày lập hoá đơn, định dạng dd/mm/yyyy" },
    { key: "Đơn vị bán hàng", type: "string" },
    { key: "Mã số thuế người bán", type: "string" },
    { key: "Tên người mua hàng", type: "string" },
    { key: "Hàng hoá", type: "table", description: "Mỗi dòng hàng hoá, dịch vụ trên hoá đơn là một phần tử, theo thứ tự xuất hiện", fields: [
      { key: "Tên hàng hoá, dịch vụ", type: "string" }, { key: "Đơn vị tính", type: "string" }, { key: "Số lượng", type: "string" },
      { key: "Đơn giá", type: "string", description: "Giữ nguyên dạng in" }, { key: "Thành tiền", type: "string", description: "Giữ nguyên dạng in" }] },
    { key: "Tổng tiền thanh toán", type: "string", description: "Tổng tiền thanh toán bằng số, giữ nguyên dạng in" },
    { key: "Số tiền viết bằng chữ", type: "string" },
  ] },
  id_card: { label: "Căn cước công dân", fields: [
    { key: "Số định danh cá nhân", type: "string" },
    { key: "Họ, chữ đệm và tên", type: "string" },
    { key: "Ngày, tháng, năm sinh", type: "string", description: "Định dạng dd/mm/yyyy" },
    { key: "Giới tính", type: "string" },
    { key: "Quốc tịch", type: "string" },
    { key: "Nơi cư trú", type: "string" },
    { key: "Ngày, tháng, năm hết hạn", type: "string", description: "Định dạng dd/mm/yyyy" },
  ] },
  signed_form: { label: "Biểu mẫu có vùng ký", fields: [
    { key: "Tên biểu mẫu", type: "string", description: "Tiêu đề của biểu mẫu, giữ nguyên dạng in" },
    { key: "Ngày lập", type: "string", description: "Định dạng dd/mm/yyyy" },
    { key: "Người ký", type: "object", description: "Vùng ký xác nhận của người lập", fields: [
      { key: "Họ và tên", type: "string" }, { key: "Chức danh", type: "string" },
      { key: "Đã ký", type: "boolean", description: "Có chữ ký tay trong vùng ký" }, { key: "Đã đóng dấu", type: "boolean", description: "Có con dấu trong vùng ký" }] },
  ] },
};

function remembered(): KieDraft[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : null;
    return Array.isArray(parsed) && parsed.length > 0 ? (parsed as KieFieldSpec[]).map(draft) : [draft()];
  } catch { return [draft()]; }
}

/** The editor rows as the schema the server takes; null with the first problem when a row is not ready to send. */
export function toSchema(rows: KieDraft[], depth = 1): { fields: KieFieldSpec[] } | { error: string } {
  const fields: KieFieldSpec[] = [];
  const names = new Set<string>();
  for (const row of rows) {
    const key = row.key.trim().replace(/\s+/g, " ");
    if (!key) return { error: "Mỗi trường cần có tên." };
    if (names.has(key)) return { error: `Tên trường bị trùng trong cùng một cấp: ${key}` };
    names.add(key);
    const field: KieFieldSpec = { key, type: row.type };
    const description = row.description.trim();
    if (description) field.description = description;
    if (row.type === "object" || row.type === "table") {
      if (row.fields.length === 0) return { error: `Trường “${key}” kiểu ${row.type} cần ít nhất một trường con.` };
      if (depth >= MAX_DEPTH) return { error: `Trường “${key}” lồng quá ${MAX_DEPTH} cấp.` };
      const children = toSchema(row.fields, depth + 1);
      if ("error" in children) return children;
      field.fields = children.fields;
    }
    fields.push(field);
  }
  return { fields };
}

function countRows(rows: KieDraft[]): number {
  return rows.reduce((total, row) => total + 1 + countRows(row.fields), 0);
}

function update(rows: KieDraft[], id: number, change: (row: KieDraft) => KieDraft | null): KieDraft[] {
  return rows.flatMap((row) => {
    if (row.id === id) { const next = change(row); return next ? [next] : []; }
    return [{ ...row, fields: update(row.fields, id, change) }];
  });
}

function Rows({ rows, depth, disabled, onChange }: { rows: KieDraft[]; depth: number; disabled: boolean; onChange: (id: number, change: (row: KieDraft) => KieDraft | null) => void }) {
  return <>{rows.map((row) => {
    const nestable = row.type === "object" || row.type === "table";
    return <Row key={row.id} row={row} depth={depth} disabled={disabled} nestable={nestable} onChange={onChange}>
      {nestable && row.fields.length > 0 && <Rows rows={row.fields} depth={depth + 1} disabled={disabled} onChange={onChange} />}
    </Row>;
  })}</>;
}

function Row({ row, depth, disabled, nestable, onChange, children }: {
  row: KieDraft; depth: number; disabled: boolean; nestable: boolean; onChange: (id: number, change: (row: KieDraft) => KieDraft | null) => void; children?: React.ReactNode;
}) {
  return <>
    <tr className={`infer-kie-row${nestable ? " branch" : ""}`} data-testid="infer-kie-row" data-depth={depth}>
      <td className="infer-kie-name" style={{ "--depth": depth } as CSSProperties}>
        <Input size="small" value={row.key} maxLength={100} placeholder={depth ? "Tên trường con" : "Tên trường, vd. Số hoá đơn"} disabled={disabled}
          aria-label="Tên trường" data-testid="infer-kie-key" onChange={(event) => onChange(row.id, (current) => ({ ...current, key: event.target.value }))} /></td>
      <td><Select size="small" value={row.type} disabled={disabled} aria-label="Kiểu dữ liệu" data-testid="infer-kie-type" popupMatchSelectWidth={false}
        options={TYPES.map((type) => ({ value: type, label: type, disabled: (type === "object" || type === "table") && depth + 1 >= MAX_DEPTH }))}
        onChange={(type: KieFieldType) => onChange(row.id, (current) => ({ ...current, type, fields: (type === "object" || type === "table") && current.fields.length === 0 ? [draft()] : current.fields }))} /></td>
      <td className="infer-kie-actions">
        {nestable && depth + 1 < MAX_DEPTH && <Tooltip title="Thêm trường con (cột của bảng)"><Button size="small" type="text" icon={<SubnodeOutlined />} aria-label={`Thêm trường con của ${row.key || "trường"}`}
          disabled={disabled} data-testid="infer-kie-add-child" onClick={() => onChange(row.id, (current) => ({ ...current, fields: [...current.fields, draft()] }))} /></Tooltip>}
        <Tooltip title="Xoá trường"><Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label={`Xoá ${row.key || "trường"}`}
          disabled={disabled} data-testid="infer-kie-remove" onClick={() => onChange(row.id, () => null)} /></Tooltip>
      </td>
    </tr>
    <tr className="infer-kie-description-row" data-depth={depth}>
      <td colSpan={3} className="infer-kie-name" style={{ "--depth": depth } as CSSProperties}>
        <Input size="small" variant="borderless" value={row.description} maxLength={500} placeholder="Description · nghĩa của trường, định dạng, phạm vi giá trị" disabled={disabled}
          aria-label="Mô tả trường" data-testid="infer-kie-description" onChange={(event) => onChange(row.id, (current) => ({ ...current, description: event.target.value }))} /></td>
    </tr>
    {children}
  </>;
}

/**
 * The KIE schema editor of the Infer page: the Name / Type / Description table of the dataset viewer, editable,
 * nested for object and table fields. The prompt shown below is the one the server renders for this schema, so the
 * page never builds its own copy of the model's training prompt.
 */
export default function InferKieSchema({ rows, disabled, pages, onRows }: {
  rows: KieDraft[]; disabled: boolean; pages: number; onRows: (rows: KieDraft[]) => void;
}) {
  const schema = useMemo(() => toSchema(rows), [rows]);
  const [preview, setPreview] = useState<{ language: string; prompt: string } | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [open, setOpen] = useState(false);
  const fieldsJson = "fields" in schema ? JSON.stringify(schema.fields) : "";
  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(rows.map(strip))); } catch { /* Chỉ mất phần ghi nhớ. */ }
  }, [rows]);
  useEffect(() => {
    if (!open || !fieldsJson) { setPreview(null); return undefined; }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      previewKiePrompt({ fields: JSON.parse(fieldsJson), pages }, controller.signal)
        .then((result) => { setPreview(result); setPreviewError(""); })
        .catch((reason) => { if (!controller.signal.aborted) setPreviewError(reason instanceof Error ? reason.message : String(reason)); });
    }, 400);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [open, fieldsJson, pages]);
  const change = (id: number, fn: (row: KieDraft) => KieDraft | null): void => onRows(update(rows, id, fn));
  return <div className="infer-kie-schema" data-testid="infer-kie-schema">
    <div className="infer-kie-toolbar">
      <span>Schema trường KIE <small>{countRows(rows)} trường</small></span>
      <Select size="small" placeholder="Mẫu nhanh" disabled={disabled} value={undefined} data-testid="infer-kie-template" popupMatchSelectWidth={false}
        options={Object.entries(KIE_TEMPLATES).map(([value, item]) => ({ value, label: item.label }))}
        onChange={(value: string) => onRows(KIE_TEMPLATES[value].fields.map(draft))} />
    </div>
    <table className="hub-kie-schema infer-kie-table" aria-label="Schema trường KIE">
      <thead><tr><th>Name <small>· Description bên dưới</small></th><th>Type</th><th aria-label="Thao tác" /></tr></thead>
      <tbody><Rows rows={rows} depth={0} disabled={disabled} onChange={change} /></tbody>
    </table>
    <div className="infer-kie-footer">
      <Button size="small" icon={<PlusOutlined />} disabled={disabled} data-testid="infer-kie-add" onClick={() => onRows([...rows, draft()])}>Thêm trường</Button>
      <Button size="small" type="link" data-testid="infer-kie-prompt-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Ẩn prompt gửi cho model" : "Xem prompt gửi cho model"}</Button>
    </div>
    {"error" in schema && <Alert type="warning" showIcon data-testid="infer-kie-error" message={schema.error} />}
    {open && ("error" in schema ? null : previewError ? <Alert type="error" showIcon message={previewError} />
      : <pre className="infer-kie-prompt" data-testid="infer-kie-prompt" data-language={preview?.language}>{preview ? preview.prompt : "Đang dựng prompt…"}</pre>)}
    <p className="training-hint">Tên trường là cụm danh từ, giữ nguyên trong JSON kết quả; mô tả nói nghĩa, định dạng hay phạm vi giá trị, không nói vị trí trên trang.
      PDF nhiều trang được gửi trọn trong một lần gọi; model trả một JSON cho cả tài liệu.</p>
  </div>;
}

function strip(row: KieDraft): KieFieldSpec {
  return { key: row.key, type: row.type, description: row.description, fields: row.fields.map(strip) };
}

export { remembered as rememberedKieRows };
