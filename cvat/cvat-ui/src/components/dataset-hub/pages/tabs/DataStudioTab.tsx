import { formatMessage, translate } from "i18n";
import { useEffect, useRef, useState } from "react";
import {
  Alert, Button, Empty, Input, InputNumber, Select, Spin,
} from "antd";
import {
  Code2, Download, Play, Search, Table2,
} from "lucide-react";
import { queryDataStudio } from "../../api/client";
import { useDatasetVersions } from "../../api/useDatasetQueries";
import type { StudioResult } from "../../api/client";
import type { AliasItem } from "../../api/types";
import { useAuthenticatedThumbnail } from "../../api/useAuthenticatedThumbnail";
import type { VersionContext } from "../versionContext";
import ImageInspector from "../workspace/ImageInspector";
import StudioEditor from "./StudioEditor";
import "./data-studio.css";

const DEFAULT_SQL = "SELECT *\nFROM data\nLIMIT 10;";
const SNIPPETS = [
  { label: translate("Xem dữ liệu"), value: DEFAULT_SQL },
  {
    label: translate("10 ảnh có nhãn header"),
    value:
     "SELECT DISTINCT image, file_name\nFROM data\nWHERE category = 'header'\nLIMIT 10;",
  },
  {
    label: translate("Tìm nội dung title"),
    value:
     "SELECT image, file_name, category, text\nFROM data\nWHERE category = 'title'\n  AND text ILIKE '%giấy xuất kho%'\nLIMIT 10;",
  },
  {
    label: translate("Thống kê loại nhãn"),
    value:
     "SELECT category, COUNT(*) AS count\nFROM data\nWHERE category IS NOT NULL\nGROUP BY category\nORDER BY count DESC;",
  },
];
const FIELDS = [["image", "string"], ["file_name", "string"], ["path", "string"], ["split", "string"],
  ["width", "int32"], ["height", "int32"], ["category", "string"], ["text", "string"]];
type StudioMode = "simple" | "sql";
type SearchForm = { table: string; category: string; text: string; fileName: string; limit: number };
const DEFAULT_FORM: SearchForm = {
  table: "data", category: "", text: "", fileName: "", limit: 10,
};

function sqlString(value: string): string { return `'${value.replace(/'/g, "''")}'`; }
function likePattern(value: string): string { return sqlString(`%${value.replace(/([%_\\])/g, "\\$1")}%`); }
function searchSql(form: SearchForm): string {
  const conditions: string[] = [];
  if (form.category.trim()) conditions.push(`category = ${sqlString(form.category.trim())}`);
  if (form.text.trim()) conditions.push(`text ILIKE ${likePattern(form.text.trim())}`);
  if (form.fileName.trim()) conditions.push(`file_name ILIKE ${likePattern(form.fileName.trim())}`);
  return ["SELECT DISTINCT image, file_name, path, split", `FROM ${form.table}`,
    ...(conditions.length ? [`WHERE ${conditions.join("\n  AND ")}`] : []), `LIMIT ${form.limit};`].join("\n");
}

function StudioImage({ item, onOpen }: { item: AliasItem; onOpen: () => void }): JSX.Element {
  const thumbnail = useAuthenticatedThumbnail(item.content_sha256);
  return <button type="button" className="studio-image" data-testid={`studio-image-${item.alias_id}`} onClick={
    onOpen} aria-label={formatMessage("Xem {0}", [String(item.original_name)])}>
    {thumbnail.src ? <img src={thumbnail.src} alt={item.original_name} /> : <span>{thumbnail.error ? translate("Lỗi ảnh") :
      "…"}</span>}
  </button>;
}

function downloadCsv(result: StudioResult): void {
  const csv = [result.columns, ...result.rows].map((row) => row.map((value) => `"${String(value ?? "").replace(/"/g,
    '""')}"`).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const anchor = document.createElement("a"); anchor.href = url; anchor.download = "data-studio-results.csv";
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function DataStudioTab({
  datasetId, versionContext, onVersionContextChange, onAssignment, onUpdated,
}: {
  datasetId: string; versionContext: VersionContext; onVersionContextChange: (value: VersionContext) => void;
  onAssignment: () => void; onUpdated: () => void;
}): JSX.Element {
  const version = versionContext.kind === "frozen" ? versionContext.dataset_version : null;
  const versionsQuery = useDatasetVersions(datasetId);
  const versions = versionsQuery.data ?? [];
  const versionsError = versionsQuery.error?.message ?? null;
  const [draft, setDraft] = useState(DEFAULT_SQL);
  const [mode, setMode] = useState<StudioMode>("simple");
  const [form, setForm] = useState<SearchForm>(DEFAULT_FORM);
  const [query, setQuery] = useState({ sql: DEFAULT_SQL });
  const [result, setResult] = useState<StudioResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState<AliasItem | null>(null);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => {
    const abort = new AbortController(); controller.current = abort;
    let timer: number | undefined;
    setLoading(true); setResult(null); setError(null); setSelected(null);
    async function load(): Promise<void> {
      try {
        const next = await queryDataStudio(datasetId, version, query.sql, abort.signal);
        if (abort.signal.aborted) return;
        setResult(next); setError(next.error);
        if (next.state === "building") timer = window.setTimeout(() => { void load(); }, 5000);
        else setLoading(false);
      } catch (reason) { if (!abort.signal.aborted) { setError(String(reason)); setLoading(false); } }
    }
    void load();
    return () => { abort.abort(); window.clearTimeout(timer); };
  }, [datasetId, version, query]);
  const runSql = (): void => { if (draft.trim()) setQuery({ sql: draft }); };
  const runSearch = (): void => {
    const sql = searchSql(form);
    setDraft(sql);
    setQuery({ sql });
  };
  const ready = result?.state === "ready";
  return <section className="data-studio" data-testid="data-studio">
    <header className="studio-heading"><h2><Table2 size={22} />{translate("Data Studio")}</h2>
      <label>{`${translate("Phiên bản")} `}<select data-testid="studio-version" aria-label={translate("Phiên bản Data Studio")} value={version ?? ""}
        onChange={(event) => onVersionContextChange(event.target.value ? {
          kind: "frozen",
          dataset_version:
           event.target.value,
        } : { kind: "live" })}>
        <option value="">{translate("Bản đang làm")}</option>{versions.map((item) => <option key={item.dataset_version} value={
          item.dataset_version}>{item.dataset_version}</option>)}
      </select></label></header>
    {versionsError && <Alert type="error" message={versionsError} />}
    <div className="studio-workbench">
      <section className="studio-results" aria-label={translate("Query results")}>
        <div className="studio-section-heading"><strong>{translate("Kết quả")}</strong><span>{ready ?
          formatMessage("{0} dòng · {1} ms", [String(result.rows.length), String(result.elapsed_ms)]) : ""}</span>
        <Button data-testid="studio-export" size="small" icon={<Download size={14} />} disabled={!ready} onClick={
          () => { if (result) downloadCsv(result); }}>CSV</Button></div>
        {error && <Alert data-testid="studio-error" type="error" showIcon message={error} />}
        {loading ? <div className="studio-empty" role="status"><Spin /><p>{result?.state === "building" ?
          translate("Đang chuẩn bị chỉ mục. Kết quả sẽ tự cập nhật…") : translate("Đang chạy truy vấn…")}</p></div> : ready &&
           result.rows.length ? <div className="studio-table-scroll">
            <table data-testid="studio-results-table"><thead><tr><th>#</th>{result.columns.map((name, index) => <th
              key={index}>{name}<small>{FIELDS.find(([field]) => field === name)?.[1] ?? "result"}</small></th>)}
            </tr></thead>
            <tbody>{result.rows.map((row, rowIndex) => <tr key={rowIndex}><td>{rowIndex + 1}</td>{row.map((value,
              columnIndex) => {
              const image = result.columns[columnIndex] === "image" ? result.images.find((item) => item.content_sha256 === value) : null;
              return <td key={columnIndex}>{image ? <StudioImage item={image} onOpen={() => setSelected(image)} /> :
                <span className="studio-cell" title={String(value ?? "")}>{value === null ? <em>null</em> :
                  String(value)}</span>}</td>;
            })}</tr>)}</tbody></table>
          </div> : !error && <div className="studio-empty"><Empty description={ready ? translate("0 rows") :
            translate("Chạy SQL để xem kết quả")} /></div>}
        {result?.truncated && <div className=
          "studio-result-note">{translate("Hiển thị 100 dòng đầu. Dùng LIMIT / OFFSET để thu hẹp kết quả.")}</div>}
        {draft !== query.sql && <div className=
          "studio-result-note">{translate("SQL đã thay đổi · Chọn Run Query để cập nhật kết quả.")}</div>}
      </section>
      <aside className="studio-console" aria-label={translate("Công cụ tìm dữ liệu")}>
        <div className="studio-mode-tabs" role="tablist" aria-label={translate("Chế độ tìm kiếm")}>
          <button type="button" role="tab" aria-selected={mode === "simple"} onClick={() => setMode("simple")}
          ><Search size={16} />{` ${translate("Tìm kiếm")}`}</button>
          <button type="button" role="tab" aria-selected={mode === "sql"} onClick={() => setMode("sql")}><Code2
            size={16} />{` ${translate("SQL nâng cao")}`}</button>
        </div>
        {mode === "simple" ? <div className="studio-search-form" data-testid="studio-search-form">
          <div className=
            "studio-form-intro"><strong>{translate("Tìm ảnh theo nhãn")}</strong></div>
          <label><span>{translate("Phạm vi dữ liệu")}</span><Select value={form.table} data-testid="studio-search-table"
            options={[{ value: "data", label: translate("Tất cả dữ liệu") }, { value: "train", label: translate("Train") }, {
              value:
               "val",
              label: translate("Validation"),
            }, { value: "test", label: translate("Test") }]}
            onChange={(table: string) => setForm({ ...form, table })} /></label>
          <label><span>{translate("Loại nhãn")}</span><Input value={form.category} data-testid="studio-search-category"
            placeholder={translate("Ví dụ: paragraph, header, table")}
            onChange={(event) => setForm({ ...form, category: event.target.value })} /></label>
          <label><span>{translate("Nội dung nhãn chứa")}</span><Input value={form.text} data-testid="studio-search-text"
            placeholder={translate("Ví dụ: giấy xuất kho")}
            onChange={(event) => setForm({ ...form, text: event.target.value })} /></label>
          <label><span>{translate("Tên file chứa")}</span><Input value={form.fileName} data-testid="studio-search-file"
            placeholder={translate("Ví dụ: page_001")}
            onChange={(event) => setForm({ ...form, fileName: event.target.value })} /></label>
          <label><span>{translate("Số kết quả")}</span><InputNumber min={1} max={100} value={form.limit} data-testid=
            "studio-search-limit"
          onChange={(limit) => setForm({ ...form, limit: limit ?? 10 })} /></label>
          <Button className="studio-run" type="primary" data-testid="studio-search-run" icon={<Search size={16} />}
            onClick={runSearch}>{translate("Tìm dữ liệu")}</Button>
          <details className="studio-generated-sql"><summary>{translate("Xem câu SQL được tạo")}</summary><pre>{searchSql(form)}
          </pre></details>
        </div> : <div className="studio-advanced" data-testid="studio-advanced">
          <div className="studio-section-heading"><strong><Code2 size={18} />{` ${translate("SQL Console")}`}</strong>
            <Select aria-label={translate("SQL snippets")} data-testid="studio-snippets" placeholder={translate("Câu mẫu")} value={null}
              options={SNIPPETS} onChange={(value: string) => setDraft(value)} /></div>
          <StudioEditor value={draft} onChange={setDraft} onRun={runSql} />
          <div className="studio-splits"><strong>{translate("Bảng dữ liệu")}</strong><div>{["data", translate("train"), "val",
            "test"].map((name) => <button key={name} type="button" data-testid={`studio-table-${name}`} onClick={
            () => setDraft(`SELECT *\nFROM ${name}\nLIMIT 10;`)}><Table2 size={14} />{name}</button>)}</div></div>
          <Button className="studio-run" data-testid="studio-run" icon={<Play size={16} />} disabled={!draft.trim()}
            onClick={runSql}>{`${translate("Chạy SQL")} `}<kbd>Ctrl ↵</kbd></Button>
        </div>}
        {loading && <Button data-testid="studio-cancel" onClick={() => {
          controller.current?.abort();
          setLoading(false); setResult(null);
        }}>{translate("Dừng chờ")}</Button>}
        {mode === "sql" && <><details className="studio-schema"
          open><summary>{`${translate("Các cột có thể dùng")} `}<span>{translate("8 cột")}</span></summary>
          {FIELDS.map(([name, type]) => <div key={name}><code>{name}</code><span>{type}</span></div>)}</details>
        <p className=
          "studio-help"><code>paragraph</code>, <code>header</code>, <code>table</code>{` ${translate("là giá trị của")} `}<code>category</code>{`${translate(". Ví dụ:")} `}<code>WHERE category = 'paragraph'</code>.</p>
        <p className=
          "studio-help">{`${translate("Một dòng = một nhãn trên ảnh; ảnh chưa có nhãn vẫn có dòng.")} `}<code>text</code>{` ${translate("là nội dung đã chuẩn hóa, bỏ HTML. Dùng DISTINCT image để lấy ảnh không trùng.")}`}</p>
        <details className=
          "studio-schema"><summary>{translate("SQL được hỗ trợ")}</summary><p>{translate("SELECT, WHERE, ILIKE, GROUP BY, ORDER BY, LIMIT, OFFSET, JOIN, CTE và hàm thống kê. Cú pháp DuckDB thông dụng; không hỗ trợ extension hoặc đọc file bên ngoài. Tối đa 100 dòng kết quả / 10 giây.")}</p></details>
        </>}
      </aside>
    </div>
    {selected && <ImageInspector datasetId={datasetId} item={selected} version={version} versions={versions}
      onClose={() => setSelected(null)}
      onPrevious={null} onNext={null} onAssignment={onAssignment} onUpdated={() => {
        setQuery({ ...query });
        onUpdated();
      }} />}
  </section>;
}
