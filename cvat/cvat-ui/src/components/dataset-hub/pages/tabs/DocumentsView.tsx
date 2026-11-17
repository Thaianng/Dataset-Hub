import { formatMessage, translate } from "i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  Alert, Button, Empty, Input, Spin,
} from "antd";
import { ArrowLeft, FileStack, ChevronRight } from "lucide-react";
import { useCurrentUser } from "../../api/useCurrentUser";
import { getDocumentPages, listDocuments } from "../../api/client";
import type { DocumentItem } from "../../api/client";
import type { AliasItem, VersionResponse } from "../../api/types";
import { useAuthenticatedThumbnail } from "../../api/useAuthenticatedThumbnail";
import ImageInspector from "../workspace/ImageInspector";
import "./documents-view.css";

function PageCard({ item, onOpen }: { item: AliasItem; onOpen: () => void }): JSX.Element {
  const thumbnail = useAuthenticatedThumbnail(item.content_sha256);
  const source = item.attrs.custom_source;
  const index = typeof source === "object" && source !== null && "page_index" in source ?
    Number(source.page_index) : null;
  return <button type="button" className="hub-document-page" data-testid={`document-page-${item.alias_id}`} onClick=
    {onOpen}>
    <div className="hub-document-sheet">{thumbnail.src ? <img src={thumbnail.src} alt={item.original_name} loading=
      "lazy" /> : <span>{thumbnail.error ? translate("Không tải được ảnh") : translate("Đang tải…")}</span>}</div>
    <strong>{index !== null ? formatMessage("Trang {0}", [String(index + 1)]) : item.original_name}</strong>
    <span title={item.original_name}>{item.original_name}</span>
  </button>;
}

export default function DocumentsView({
  datasetId, versions, onAssignment, onUpdated,
}: {
  datasetId: string; versions: VersionResponse[]; onAssignment: () => void; onUpdated: () => void;
}): JSX.Element {
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const [selected, setSelected] = useState<DocumentItem | null>(null);
  const [offset, setOffset] = useState(0);
  const [inspector, setInspector] = useState<number | null>(null);
  const user = useCurrentUser();
  const client = useQueryClient();
  const [debouncedQuery, setDebouncedQuery] = useState(query);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query), 200);
    return () => window.clearTimeout(timer);
  }, [query]);
  const documentsQuery = useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "documents", debouncedQuery, cursor],
    queryFn: ({ signal }) => listDocuments(datasetId, debouncedQuery, cursor, signal),
    enabled: selected === null,
  });
  const pagesQuery = useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "document-pages", selected?.document_id, offset],
    queryFn: ({ signal }) => getDocumentPages(datasetId, selected!.document_id, offset, signal),
    enabled: selected !== null,
  });
  const documents = documentsQuery.data?.items ?? [];
  const nextCursor = documentsQuery.data?.next_cursor ?? null;
  const pages = pagesQuery.data?.items ?? [];
  const nextOffset = pagesQuery.data?.next_offset ?? null;
  const activeQuery = selected ? pagesQuery : documentsQuery;
  const loading = activeQuery.isPending;
  const error = activeQuery.error?.message;
  useEffect(() => setInspector(null), [selected, offset, cursor, debouncedQuery]);
  function refresh(): void {
    setInspector(null);
    void client.invalidateQueries({ queryKey: ["dataset", user?.user_id, datasetId] });
  }
  return <section className="hub-documents" aria-label={translate("Tài liệu nhiều trang")} data-testid="documents-view">
    <div className="hub-documents-heading">
      {selected ? <div><Button icon={<ArrowLeft size={16} />} data-testid="documents-back" onClick={() => {
        setSelected(null); setOffset(0);
      }}>{translate("Tất cả tài liệu")}</Button>
      <h3>{selected.document_id.split("/").pop()}</h3><p>{selected.sample_path} · {
        selected.page_count}{` ${translate("trang")}`}</p></div> :
        <div><h3>{translate("Tài liệu")}</h3><p>{translate("Mở tài liệu để xem các trang theo thứ tự.")}</p></div>}
      {!selected && <Input.Search aria-label={translate("Tìm tài liệu")} data-testid="documents-search" placeholder=
        {translate("Tìm theo tên hoặc thư mục…")} value={query}
      onChange={(event) => { setQuery(event.target.value); setCursor(""); setHistory([]); }} />}
    </div>
    {error && <Alert type="error" showIcon message={error} action={<Button onClick={() => refresh()}
    >{translate("Thử lại")}</Button>} />}
    {loading ? <div className="hub-documents-loading" role="status"><Spin />{` ${translate("Đang tải…")}`}</div> : selected ? <>
      {pages.length === 0 ? <Empty description={translate("Tài liệu không còn trang trong bản đang làm.")} /> :
        <div className="hub-document-pages">{pages.map((item, index) => <PageCard key={item.alias_id} item={item}
          onOpen={() => setInspector(index)} />)}</div>}
      <div className="hub-documents-pagination"><Button disabled={offset === 0} onClick={() => setOffset(Math.max(0,
        offset - 24))}>{translate("Trang trước")}</Button>
      <span>{offset + (pages.length ? 1 : 0)}–{offset + pages.length} / {selected.page_count}{` ${translate("trang")}`}</span>
      <Button disabled={nextOffset === null} onClick={() => { if (nextOffset !== null) setOffset(nextOffset); }}
      >{translate("Trang sau")}</Button></div>
    </> : <>
      {documents.length === 0 ? <Empty description=
        {translate("Chưa có tài liệu Custom phù hợp. Dữ liệu cần metadata tài liệu và thứ tự trang.")} /> :
        <div className="hub-document-list">{documents.map((item) => <button type="button" key={item.document_id}
          data-testid={`document-open-${item.document_id}`}
          className="hub-document-row" onClick={() => { setSelected(item); setOffset(0); }}>
          <span className="hub-document-icon"><FileStack size={24} aria-hidden="true" /></span>
          <span className="hub-document-name"><strong>{item.document_id.split("/").pop()}</strong><small>{
            item.sample_path}</small></span>
          <span className="hub-document-count">{item.page_count}{` ${translate("trang")}`}</span><ChevronRight size={18} aria-hidden=
            "true" />
        </button>)}</div>}
      <div className="hub-documents-pagination"><Button data-testid="documents-first" disabled={!cursor} onClick={
        () => { setCursor(""); setHistory([]); }}>{translate("Về đầu")}</Button>
      <Button disabled={!history.length} onClick={() => {
        setCursor(history[history.length - 1]);
        setHistory(history.slice(0, -1));
      }}>{translate("Trang trước")}</Button>
      <Button disabled={!nextCursor} onClick={() => {
        if (nextCursor) {
          setHistory([...history, cursor].slice(-30)); setCursor(nextCursor);
        }
      }}>{translate("Trang sau")}</Button></div>
    </>}
    {inspector !== null && pages[inspector] && <ImageInspector datasetId={datasetId} item={pages[inspector]}
      version={null} versions={versions}
      onClose={() => setInspector(null)} onPrevious={inspector > 0 ? () => setInspector(inspector - 1) : null}
      onNext={inspector < pages.length - 1 ? () => setInspector(inspector + 1) : null} onAssignment={onAssignment}
      onUpdated={() => { refresh(); onUpdated(); }} />}
  </section>;
}
