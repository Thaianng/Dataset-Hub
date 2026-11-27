import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FormEvent, useEffect, useMemo, useRef, useState,
} from "react";
import { Button, Checkbox } from "antd";
import { DeleteOutlined } from "@ant-design/icons";
import {
  ArrowDown, ArrowUpToLine, LayoutGrid, Rows3, FileStack,
} from "lucide-react";
import { useCurrentUser } from "../../api/useCurrentUser";
import { useDatasetVersions, useDatasetWorkingState } from "../../api/useDatasetQueries";
import DocumentsView from "./DocumentsView";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import {
  getVersionMembers, searchAssets, getWorkspaceSummary, listPrelabelRuns,
} from "../../api/client";
import type { AliasItem, ImageSummary } from "../../api/types";
import { useAuthenticatedThumbnail } from "../../api/useAuthenticatedThumbnail";
import type { VersionContext } from "../versionContext";
import ImageInspector from "../workspace/ImageInspector";
import AudioInspector from "../workspace/AudioInspector";
import { formatDuration, formatSampleRate } from "../workspace/audioFormat";
import UpdateDatasetDialog from "../workspace/UpdateDatasetDialog";
import DatasetSchemaDialog from "../workspace/DatasetSchemaDialog";
import CompareVersionsDialog from "./CompareVersionsDialog";
import PrelabelRunViewer from "./PrelabelRunViewer";
import "../workspace/data-workspace.css";
import { cn } from "../../lib/utils";
import { ListSkeleton, Skeleton } from "../../components/ui/skeleton";
import {
  NO_SYNTHETIC_FILTERS, pageSynthetic, syntheticAttrs, type SyntheticFilters, type SyntheticSummary,
} from "../workspace/synthetic";

const IMAGE_STATUS = { unlabeled: translate("Chưa có nhãn"), labeled: translate("Có nhãn") };
function ImageStatus({ summary }: { summary: ImageSummary | undefined }): React.JSX.Element {
  return <span className={`hub-image-status ${summary?.status ?? "loading"}`}>{summary ?
    IMAGE_STATUS[summary.status] : translate("Đang tải…")}</span>;
}

function formatBytes(value: number): string {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

function displayPath(item: AliasItem): string {
  return item.original_path || item.original_name;
}

// Chỉ dùng ở chế độ Live: /v1/assets/search không dedup ở server, một
// content_sha256 có thể xuất hiện nhiều lần (nhiều lần nộp cùng ảnh). Chế độ
// xem 1 version cụ thể KHÔNG cần hàm này — server (/members) đã dedup bằng
// DISTINCT ON trước khi cắt trang, xem storage_api/app.py::get_version_members.
function uniqueAssets(items: AliasItem[]): AliasItem[] {
  const hashes = new Set<string>();
  return items.filter((item) => {
    if (hashes.has(item.content_sha256)) return false;
    hashes.add(item.content_sha256);
    return true;
  });
}

/** Recordings have no picture: a fixed tile with the duration, and no thumbnail request. */
function AudioTile({ item, onOpen }: { item: AliasItem; onOpen: () => void }): React.JSX.Element {
  return (
    <button type="button" className="dataset-image-preview hub-audio-tile" onClick={onOpen}
      title={formatMessage("Nghe {0}", [String(item.original_name)])}
      aria-label={formatMessage("Nghe {0}", [String(item.original_name)])} data-testid={`audio-tile-${item.content_sha256}`}>
      <svg viewBox="0 0 48 24" aria-hidden focusable="false">
        {[4, 10, 16, 22, 28, 34, 40].map((x, index) => {
          const height = [8, 16, 22, 12, 18, 10, 6][index];
          return <rect key={x} x={x} y={12 - height / 2} width="3" height={height} rx="1.5" />;
        })}
      </svg>
      {item.duration_ms ? <span>{formatDuration(item.duration_ms)}</span> : null}
    </button>
  );
}

/** "0:02 · 16 kHz" for recordings, "640 × 480" for images. */
function mediaSize(item: AliasItem): string {
  if (item.kind === "audio") {
    return [item.duration_ms ? formatDuration(item.duration_ms) : null,
      item.sample_rate ? formatSampleRate(item.sample_rate) : null].filter(Boolean).join(" · ");
  }
  return `${item.width} × ${item.height}`;
}

function LazyThumbnail({ item, onOpen }: { item: AliasItem; onOpen: () => void }): React.JSX.Element {
  if (item.kind === "audio") return <AudioTile item={item} onOpen={onOpen} />;
  return <ImageThumbnail item={item} onOpen={onOpen} />;
}

function ImageThumbnail({ item, onOpen }: { item: AliasItem; onOpen: () => void }): React.JSX.Element {
  const container = useRef<HTMLElement>(null);
  const [visible, setVisible] = useState(false);
  const thumbnail = useAuthenticatedThumbnail(visible ? item.content_sha256 : null);

  useEffect(() => {
    const element = container.current;
    if (!element) return undefined;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        setVisible(true);
        observer.disconnect();
      },
      { rootMargin: "48px 0px", threshold: 0.01 },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return (
    <button
      type="button"
      ref={container as React.RefObject<HTMLButtonElement>}
      className="dataset-image-preview"
      onClick={onOpen}
      title={formatMessage("Xem {0}", [String(item.original_name)])}
      aria-label={formatMessage("Xem {0}", [String(item.original_name)])}
    >
      {thumbnail.src !== null ? (
        <img src={thumbnail.src} alt={item.original_name} decoding="async" loading="lazy" />
      ) : (
        <span className="dataset-image-placeholder" title={thumbnail.error ?? undefined}>
          {thumbnail.error === null ? "IMG" : translate("ERR")}
        </span>
      )}
    </button>
  );
}

/* Ô trong chế độ lưới: ảnh lớn hơn nhiều so với thumbnail 40px của bảng,
   nên soát nội dung bằng mắt nhanh hơn hẳn. Tên file nằm dưới, cắt bớt. */
function GridCell({
  item, summary, onOpen, selection, checked,
}: {
  item: AliasItem; summary: ImageSummary | undefined; onOpen: () => void; selection: React.ReactNode; checked: boolean;
}): React.JSX.Element {
  return (
    <figure className={`dh-grid-cell${checked ? " hub-image-selected" : ""}`} data-image-hash={item.content_sha256}
      data-testid={`image-card-${item.content_sha256}`}>
      {selection && <div className="hub-grid-selection">{selection}</div>}
      <LazyThumbnail item={item} onOpen={onOpen} />
      <figcaption title={item.original_name}>{item.original_name}</figcaption>
      <SyntheticCaption item={item} />
      <div className="hub-grid-label-state"><ImageStatus summary={summary} /><span>{summary?.label_count ??
         "—"}{` ${translate("nhãn")}`}</span></div>
    </figure>
  );
}

function SyntheticCaption({ item }: { item: AliasItem }): React.JSX.Element {
  const synthetic = pageSynthetic(item);
  if (!synthetic) return null;
  return <small className="hub-synthetic-caption" title={synthetic.degradations.join(", ")}>
    {synthetic.form}{` ${translate("· tr.")}`}{synthetic.page}{synthetic.degradations.length > 0 ?
      ` · ${synthetic.degradations.join(", ")}` : ""}
  </small>;
}

const SYNTHETIC_SELECTS: { key: keyof SyntheticFilters; options: keyof SyntheticSummary["filters"]; label:
string }[] = [
  { key: "form", options: "forms", label: translate("form") },
  { key: "degradation", options: "degradations", label: translate("degradation") },
  { key: "profile", options: "profiles", label: translate("profile") },
  { key: "characteristic", options: "characteristics", label: translate("characteristic") },
];

export default function ViewerTab({
  datasetId,
  totalRows,
  versionContext,
  onVersionContextChange,
  onAssignment,
  onUpdated,
  synthetic,
  initialForm,
  prelabelRunId,
  onPrelabelRunChange,
}: {
  datasetId: string;
  totalRows: number;
  versionContext: VersionContext;
  onVersionContextChange: (next: VersionContext) => void;
  onAssignment: () => void;
  onUpdated: () => void;
  synthetic: SyntheticSummary | null;
  initialForm: string;
  prelabelRunId: string | null;
  onPrelabelRunChange: (runId: string) => void;
}): React.JSX.Element {
  const [updating, setUpdating] = useState(false);
  const [schemaOpen, setSchemaOpen] = useState(false);
  const [workingDiff, setWorkingDiff] = useState(false);
  const workingQuery = useDatasetWorkingState(datasetId);
  const working = workingQuery.data;
  const [query, setQuery] = useState("");
  const [mime, setMime] = useState("");
  const [sourceSystem, setSourceSystem] = useState("");
  const [syntheticFilters, setSyntheticFilters] = useState<SyntheticFilters>({
    ...NO_SYNTHETIC_FILTERS,
    form:
     initialForm,
  });
  // Bảng để soát metadata, lưới để soát nội dung ảnh — hai việc khác nhau
  // nên để người dùng chọn, ghi nhớ trong phiên qua localStorage.
  const [view, setView] = useState<"table" | "grid" | "documents">(() => {
    try {
      return localStorage.getItem("dh-viewer-mode") === "grid" ? "grid" : "table";
    } catch {
      return "table";
    }
  });
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedHash, setSelectedHash] = useState<string | null>(null);
  const [checkedHashes, setCheckedHashes] = useState<Set<string>>(new Set());
  const selectionAnchor = useRef<string | null>(null);
  const selectionDrag = useRef<{ pointerId: number; startX: number; startY: number; base: ReadonlySet<string>;
    moved: boolean } | null>(null);
  const [marquee, setMarquee] = useState<{ left: number; top: number; width: number; height: number } | null>(null);
  const [removing, setRemoving] = useState(false);

  useEffect(() => {
    try {
      localStorage.setItem("dh-viewer-mode", view);
    } catch {
      // Chế độ riêng tư / chặn site data: bỏ qua, chỉ mất ghi nhớ.
    }
  }, [view]);
  const versionsQuery = useDatasetVersions(datasetId);
  const versions = versionsQuery.data ?? [];
  const versionsError = versionsQuery.error?.message ?? null;
  const user = useCurrentUser();
  const client = useQueryClient();
  const [search, setSearch] = useState({
    query: "", mime: "", sourceSystem: "", attrs: syntheticAttrs(syntheticFilters),
  });
  const prelabelRuns = useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "prelabel-runs"],
    queryFn: ({ signal }) => listPrelabelRuns(datasetId, signal),
    refetchInterval: (result) => (result.state.data?.some((run) => ["pending", "running", "paused", "merging"].includes(run.status)) ? 3000 : 30_000),
  });
  const prelabelRun = prelabelRuns.data?.find((run) => run.run_id === prelabelRunId);
  const isLive = versionContext.kind === "live" && prelabelRunId === null;
  const versionName = versionContext.kind === "frozen" ? versionContext.dataset_version : null;
  const liveQuery = useInfiniteQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "assets", search],
    queryFn: ({ pageParam, signal }) => searchAssets({
      dataset_id: datasetId,
      query: search.query,
      mime: search.mime || null,
      source_system: search.sourceSystem || null,
      attrs_contains: search.attrs,
      limit: 60,
      cursor: pageParam,
    }, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    maxPages: 3,
    enabled: isLive && view !== "documents",
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const frozenQuery = useInfiniteQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "members", versionName],
    queryFn: ({ pageParam, signal }) => getVersionMembers(
      datasetId, versionName!, { cursor: pageParam, limit: 60 }, signal,
    ),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    maxPages: 3,
    enabled: versionContext.kind === "frozen" && prelabelRunId === null && view !== "documents",
  });
  const items = useMemo(() => (isLive ?
    uniqueAssets(liveQuery.data?.pages.flatMap((page) => page.items) ?? []) :
    frozenQuery.data?.pages.flatMap((page) => page.items) ?? []),
  [isLive, liveQuery.data, frozenQuery.data]);
  const activeQuery = isLive ? liveQuery : frozenQuery;
  // An audio dataset holds only recordings (the server enforces one media kind per dataset).
  const audioView = items.length > 0 && items.every((item) => item.kind === "audio");
  const loading = activeQuery.isFetching;
  const searched = activeQuery.isSuccess;
  const error = activeQuery.error?.message ?? workingQuery.error?.message;
  const frozenMemberCount = frozenQuery.data?.pages[0]?.member_count;
  function refreshAssets(): void {
    void client.invalidateQueries({ queryKey: ["dataset", user?.user_id, datasetId] });
  }
  const hashes = items.map((item) => item.content_sha256);
  const summariesQuery = useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "image-summaries", versionName, hashes],
    queryFn: async ({ signal }): Promise<Record<string, ImageSummary>> => {
      const chunks = Array.from({ length: Math.ceil(hashes.length / 60) }, (_, index) => hashes.slice(index * 60,
        (index + 1) * 60));
      const rows = (await Promise.all(chunks.map((chunk) => getWorkspaceSummary(
        datasetId, chunk, versionName, signal,
      )))).flat();
      return Object.fromEntries(rows.map((row) => [row.content_sha256, row]));
    },
    enabled: hashes.length > 0 && view !== "documents",
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const summaries = summariesQuery.data ?? {};
  const summaryError = summariesQuery.error?.message;
  const filteredItems = statusFilter ? items.filter((item) => summaries[
    item.content_sha256]?.status === statusFilter) : items;
  const canSelect = isLive && working?.can_edit && !working.reverting_to && view !== "documents";
  const visibleChecked = filteredItems.filter((item) => checkedHashes.has(item.content_sha256)).length;
  function selectImage(hash: string, checked: boolean, shift: boolean): void {
    const anchor = filteredItems.findIndex((item) => item.content_sha256 === selectionAnchor.current);
    const target = filteredItems.findIndex((item) => item.content_sha256 === hash);
    const range = shift && anchor >= 0 && target >= 0 ?
      filteredItems.slice(Math.min(anchor, target), Math.max(anchor, target) + 1).map((item) => item
        .content_sha256) : [hash];
    if (!shift || anchor < 0) selectionAnchor.current = hash;
    setCheckedHashes((previous) => {
      const next = new Set(previous);
      for (const value of range) { if (checked) next.add(value); else next.delete(value); }
      return next;
    });
  }
  function clearImageSelection(): void {
    setCheckedHashes(new Set()); selectionAnchor.current = null; selectionDrag.current = null; setMarquee(null);
  }
  function imageSelection(item: AliasItem): React.ReactNode {
    return canSelect ? <Checkbox data-testid={`image-select-${item.content_sha256}`} aria-label={
      formatMessage("Chọn {0}", [String(item.original_name)])}
    checked={checkedHashes.has(item.content_sha256)} onChange={(event) => selectImage(item.content_sha256,
      event.target.checked,
      event.nativeEvent.shiftKey)} /> : null;
  }
  function selectModifiedClick(event: React.MouseEvent<HTMLElement>): void {
    if (!canSelect || (!event.shiftKey && !event.ctrlKey && !event.metaKey) || !(event.target instanceof Element) ||
      event.target.closest(".ant-checkbox-wrapper")) return;
    const hash = event.target.closest<HTMLElement>("[data-image-hash]")?.dataset.imageHash;
    if (!hash) return;
    event.preventDefault(); event.stopPropagation();
    selectImage(hash, event.shiftKey || !checkedHashes.has(hash), event.shiftKey);
  }
  function startSelectionDrag(event: React.PointerEvent<HTMLDivElement>): void {
    selectionDrag.current = null;
    if (!canSelect || event.pointerType !== "mouse" || event.button !== 0 || !(event.target instanceof Element) ||
      event.target.closest(".ant-checkbox-wrapper")) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    selectionDrag.current = {
      pointerId: event.pointerId,
      startX: event.clientX - bounds.left,
      startY: event.clientY - bounds.top,
      base: event.ctrlKey || event.metaKey || event.shiftKey ? new Set(checkedHashes) : new Set(),
      moved: false,
    };
  }
  function moveSelectionDrag(event: React.PointerEvent<HTMLDivElement>): void {
    const drag = selectionDrag.current;
    if (!canSelect || !drag || drag.pointerId !== event.pointerId || event.buttons !== 1) return;
    const grid = event.currentTarget;
    const bounds = grid.getBoundingClientRect();
    const x = Math.max(0, Math.min(bounds.width, event.clientX - bounds.left));
    const y = Math.max(0, Math.min(bounds.height, event.clientY - bounds.top));
    if (!drag.moved && Math.hypot(x - drag.startX, y - drag.startY) < 6) return;
    if (!drag.moved) grid.setPointerCapture(event.pointerId);
    selectionDrag.current = { ...drag, moved: true };
    event.preventDefault();
    const rectangle = {
      left: Math.min(drag.startX, x),
      top: Math.min(drag.startY, y),
      width: Math.abs(x - drag.startX),
      height: Math.abs(y - drag.startY),
    };
    const hits = Array.from(grid.querySelectorAll<HTMLElement>("[data-image-hash]")).filter((card) => {
      const item = card.getBoundingClientRect();
      return item.left < (bounds.left + rectangle.left) + rectangle.width && item.right > bounds.left +
         rectangle.left &&
        item.top < (bounds.top + rectangle.top) + rectangle.height && item.bottom > bounds.top + rectangle.top;
    }).map((card) => card.dataset.imageHash!);
    setMarquee(rectangle);
    setCheckedHashes(new Set([...drag.base, ...hits]));
    selectionAnchor.current = hits[0] ?? null;
  }
  function finishSelectionDrag(event: React.PointerEvent<HTMLDivElement>): void {
    if (selectionDrag.current?.pointerId !== event.pointerId) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(
        event.pointerId);
    }
    if (event.type === "pointercancel") selectionDrag.current = null;
    setMarquee(null);
  }
  const selectedIndex = filteredItems.findIndex((item) => item.content_sha256 === selectedHash);
  const lightboxIndex = selectedIndex < 0 ? null : selectedIndex;
  function setLightboxIndex(index: number | null): void {
    setSelectedHash(index === null ? null :
      filteredItems[index].content_sha256);
  }
  useEffect(() => { setSelectedHash(null); }, [datasetId, versionName, prelabelRunId]);
  useEffect(() => { clearImageSelection(); }, [datasetId, versionName, prelabelRunId, search, statusFilter]);

  function onSubmit(event: FormEvent): void {
    event.preventDefault();
    setSearch({
      query: query.trim(),
      mime: mime.trim(),
      sourceSystem: sourceSystem.trim(),
      attrs:
         syntheticAttrs(syntheticFilters),
    });
  }

  const selectedVersion = versions.find(
    (version) => versionContext.kind === "frozen" && version.dataset_version === versionContext.dataset_version,
  );
  const displayTotal = prelabelRunId ? prelabelRun?.n_total ?? 0 :
    isLive ? totalRows : (frozenMemberCount ?? selectedVersion?.member_count ?? 0);

  // Bộ lọc chuyên sâu mặc định gập; tự mở nếu đang có giá trị, để người
  // dùng không mất dấu bộ lọc mình đã đặt.
  const advancedCount = ((sourceSystem ? 1 : 0) + (mime ? 1 : 0)) +
     Object.values(syntheticFilters).filter(Boolean).length;
  const [advancedOpen, setAdvancedOpen] = useState(Boolean(initialForm));

  return (
    <section className="dataset-viewer" aria-label={translate("Dataset rows")}>
      <DatasetTabHeader title={translate("Dữ liệu")} description=""
        actions={<span className="hub-tab-count">{displayTotal.toLocaleString(intlLocale)}{` ${translate("ảnh")}`}</span>} />
      {isLive && <div className="hub-workspace-actions">
        {working?.can_edit && <Button data-testid="workspace-update-open" onClick={() => setUpdating(true)}>{
          working?.reverting_to?.startsWith("@update/") ? translate("Tiếp tục cập nhật") : translate("Cập nhật ảnh và nhãn")}</Button>}
        {working?.can_edit && <Button data-testid="dataset-schema-open" onClick={() => setSchemaOpen(true)}>{translate("Schema KIE")}</Button>}
        <Button data-testid="workspace-diff-open" disabled={!working} onClick={() => setWorkingDiff(true)}>{translate("So sánh phiên bản")}</Button>
      </div>}
      {schemaOpen && <DatasetSchemaDialog datasetId={datasetId} onClose={() => setSchemaOpen(false)}
        onUpdated={() => { setSchemaOpen(false); refreshAssets(); onUpdated(); }} />}
      {updating && <UpdateDatasetDialog datasetId={datasetId} removeHashes={[]} onClose={() => setUpdating(false)}
        onUpdated={() => { setUpdating(false); refreshAssets(); onUpdated(); }} />}
      {removing && <UpdateDatasetDialog datasetId={datasetId} removeHashes={Array.from(checkedHashes)} onClose={
        () => setRemoving(false)}
      onUpdated={() => {
        setRemoving(false); clearImageSelection(); setSelectedHash(null); refreshAssets();
        onUpdated();
      }} />}
      {workingDiff && working && <CompareVersionsDialog datasetId={datasetId} versionA={working.base_version}
        versionB={null} onClose={() => setWorkingDiff(false)} />}
      <div className="viewer-bar">
        <div className="dataset-viewer-config">
          <div>
            <span>{translate("Phiên bản")}</span>
            <select
              className="version-select" aria-label={translate("Phiên bản dữ liệu")} data-testid="viewer-version"
              value={prelabelRunId ? `@prelabel/${prelabelRunId}` : versionContext.kind === "live" ? "live" : versionContext.dataset_version}
              onChange={(event) => {
                const { value } = event.target;
                if (value !== "live" && view === "documents") setView("table");
                if (value.startsWith("@prelabel/")) {
                  onPrelabelRunChange(value.slice("@prelabel/".length));
                  return;
                }
                onVersionContextChange(
                  value === "live" ? { kind: "live" } : { kind: "frozen", dataset_version: value },
                );
              }}
            >
              <option value="live">{translate("Bản đang làm")}</option>
              {(prelabelRuns.data ?? []).map((run) => <option key={run.run_id} value={`@prelabel/${run.run_id}`}>
                {run.status === "paused" ? "Prelabel tạm dừng" : ["pending", "running", "merging"].includes(run.status) ? "Prelabel đang chạy" : "Prelabel"} · {run.run_id.slice(0, 8)} ({run.n_done}/{run.n_total}{` ${translate("ảnh)")}`}</option>)}
              {versions.map((version) => (
                <option key={version.dataset_version} value={version.dataset_version}>
                  {version.dataset_version} ({version.member_count.toLocaleString(intlLocale)}{` ${translate("ảnh)")}`}</option>
              ))}
            </select>
            <small>{displayTotal.toLocaleString(intlLocale)}{` ${translate("ảnh")}`}</small>
          </div>
        </div>

        {prelabelRunId === null && <div className="viewer-controls">
          <div className="dh-view-switch" role="group" aria-label={translate("Kiểu hiển thị")}>
            {([
              { key: "table" as const, label: translate("Bảng"), Icon: Rows3 },
              { key: "grid" as const, label: translate("Lưới"), Icon: LayoutGrid },
              ...(isLive ? [{ key: "documents" as const, label: translate("Tài liệu"), Icon: FileStack }] : []),
            ]).map(({ key, label, Icon }) => (
              <button
                key={key}
                type="button"
                data-testid={`viewer-mode-${key}`}
                onClick={() => { setView(key); if (key === "documents") clearImageSelection(); }}
                aria-pressed={view === key}
                className={cn("dh-view-btn", view === key && "on")}
              >
                <Icon />
                {label}
              </button>
            ))}
          </div>

          {/* Ô tên file ở ngoài (dùng thường xuyên); source_system và mime gập
            lại sau nút "Lọc" — chúng chiếm nguyên một dòng vĩnh viễn trong
            khi hiếm khi dùng. Số trên nút cho biết còn bộ lọc đang bật, nên
            không có bộ lọc nào chạy ngầm mà nhìn không thấy. */}
          {isLive && view !== "documents" && <form className="viewer-toolbar" onSubmit={onSubmit}>
            <input
              placeholder={translate("Tên file...")}
              aria-label={translate("Tìm theo tên file")} data-testid="viewer-search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <button
              type="button"
              className={`viewer-more${advancedOpen || advancedCount > 0 ? " on" : ""}`}
              onClick={() => setAdvancedOpen((open) => !open)}
              data-testid="viewer-filter-toggle" aria-expanded={advancedOpen}
              aria-controls="viewer-advanced"
            >{translate("Lọc")}{advancedCount > 0 && <span className="viewer-more-count">{advancedCount}</span>}
            </button>
            <button className="btn btn-primary" data-testid="viewer-search-submit" type="submit" disabled={loading}>
              {loading ? translate("Đang tìm...") : translate("Tìm")}
            </button>
            <div className="viewer-advanced" id="viewer-advanced" hidden={!advancedOpen}>
              <input
                placeholder={translate("source_system")}
                aria-label={translate("Lọc theo source system")}
                value={sourceSystem}
                onChange={(event) => setSourceSystem(event.target.value)}
              />
              <input
                placeholder={translate("mime (image/jpeg)")}
                aria-label={translate("Lọc theo MIME type")}
                value={mime}
                onChange={(event) => setMime(event.target.value)}
              />
              {synthetic && SYNTHETIC_SELECTS
                .filter(({ options }) => synthetic.filters[options].length > 0)
                .map(({ key, options, label }) => (
                  <select key={key} aria-label={formatMessage("Lọc theo {0}", [String(label)])} data-testid={`viewer-synthetic-${key}`}
                    value={syntheticFilters[key]}
                    onChange={(event) => setSyntheticFilters((previous) => ({
                      ...previous, [key]: event.target.value,
                    }))}>
                    <option value="">{`${translate("Mọi")} `}{label}</option>
                    {synthetic.filters[options].map((value) => <option key={value} value={value}>{value}</option>)}
                  </select>
                ))}
            </div>
          </form>}
        </div>}
      </div>

      {prelabelRunId === null && prelabelRuns.error && <div role="alert" className="error-banner">{`${translate("Không tải được danh sách lượt Prelabel:")} `}{prelabelRuns.error.message}</div>}
      {prelabelRunId && (prelabelRuns.error ? <div role="alert" className="error-banner">{prelabelRuns.error.message}</div> :
        prelabelRun ? <PrelabelRunViewer key={prelabelRunId} run={prelabelRun} /> :
          <div className="empty-state">{prelabelRuns.isPending ? translate("Đang tải lượt Prelabel…") : translate("Lượt Prelabel không thuộc dataset này hoặc không còn tồn tại.")}</div>)}
      {prelabelRunId === null && view === "documents" && <DocumentsView key={datasetId} datasetId={datasetId}
        versions={versions} onAssignment={onAssignment} onUpdated={onUpdated} />}
      {prelabelRunId === null && view !== "documents" && <>
        <div className="hub-data-status-filter"><label htmlFor="viewer-label-status">{translate("Trạng thái nhãn")}</label>
          <select id="viewer-label-status" data-testid="viewer-label-status" value={statusFilter} onChange={
            (event) => { setStatusFilter(event.target.value); setLightboxIndex(null); }}>
            <option value="">{translate("Tất cả ảnh đã tải (")}{items.length})</option>{Object.entries(IMAGE_STATUS).map(([value,
              label]) => <option key={value} value={value}>{label}</option>)}
          </select><span>{versionName ? translate("Phiên bản chỉ xem") : translate("Bản đang làm · có thể gồm nhãn chưa nghiệm thu")}</span></div>
        {canSelect && items.length > 0 && <div className={cn("hub-image-selection", checkedHashes.size > 0 &&
          "has-selection")} data-testid="viewer-selection-bar">
          <div className="hub-image-selection-bar">
            <div className="hub-image-selection-summary">
              <Checkbox data-testid="image-select-visible" disabled={filteredItems.length === 0}
                checked={filteredItems.length > 0 && visibleChecked === filteredItems.length}
                indeterminate={visibleChecked > 0 && visibleChecked < filteredItems.length}
                onChange={(event) => {
                  const { checked } = event.target;
                  selectionAnchor.current = null;
                  setCheckedHashes((previous) => {
                    const next = new Set(previous);
                    for (const item of filteredItems) {
                      if (checked) next.add(item.content_sha256); else next.delete(item.content_sha256);
                    }
                    return next;
                  });
                }}>{`${translate("Chọn")} `}<strong>{filteredItems.length}</strong>{` ${translate("ảnh đang hiển thị")}`}</Checkbox>
              <span className="hub-image-selection-count" role="status" data-testid="image-selection-count">{`${translate("Đã chọn")} `}<strong>{checkedHashes.size}</strong>{` ${translate("ảnh")}`}</span>
              {checkedHashes.size > 0 && <Button type="text" data-testid="image-selection-clear" onClick={
                clearImageSelection}>{translate("Bỏ chọn")}</Button>}
            </div>
            <Button danger icon={<DeleteOutlined />} data-testid="images-remove" disabled={checkedHashes.size === 0}
              onClick={() => setRemoving(true)}>{`${translate("Xóa")} `}{checkedHashes.size > 0 ? formatMessage("{0} ảnh", [String(checkedHashes.size)]) :
                translate("ảnh đã chọn")}</Button>
          </div>
          <div className="hub-image-selection-hint">
            <span><kbd>Shift</kbd>{` ${translate("+ click để chọn dải")}`}</span>
            <span><kbd>Ctrl/Cmd</kbd>{` ${translate("+ click để chọn thêm")}`}</span>
            {view === "grid" && <span>{translate("Kéo chuột để quét chọn")}</span>}
          </div>
        </div>}
        {summaryError && <div className="error-banner" role="alert">{`${translate("Không tải được trạng thái nhãn:")} `}{
          summaryError}</div>}
        {statusFilter && filteredItems.length === 0 && <div className=
          "empty-state">{translate("Không có ảnh khớp trạng thái trong các ảnh đã tải.")}</div>}
        {versionsError !== null && (
          <div className="error-banner">{`${translate("Không tải được danh sách version:")} `}{versionsError}</div>
        )}

        {error && (
          <div className="error-banner">{`${translate("Lỗi gọi")} `}{isLive ? "/v1/assets/search" : "/v1/versions/.../members"}: {error}
          </div>
        )}

        {searched && items.length === 0 && !error && (
          <div className="empty-state">
            {isLive ? translate("Không tìm thấy ảnh nào cho dataset này.") : translate("Phiên bản này không có ảnh.")}
          </div>
        )}

        {!searched && loading && !error && (
          view === "grid" ? (
            <div className="dh-grid" role="status" aria-busy="true" aria-label={translate("Đang tải ảnh")}>
              {Array.from({ length: 12 }).map((_, i) => (
                <div key={i} className="dh-grid-cell">
                  <Skeleton style={{ height: 160, borderRadius: "var(--radius-md)" }} />
                  <Skeleton className="h-2.5" style={{ width: `${60 + ((i * 11) % 30)}%` }} />
                </div>
              ))}
            </div>
          ) : (
            <ListSkeleton rows={6} height={52} label={translate("Đang tải dữ liệu")} />
          )
        )}

        {items.length > 0 && view === "grid" && (
          <div className={`dh-grid${canSelect ? " hub-selectable-grid" : ""}`} data-testid="viewer-image-grid"
            onPointerDown={startSelectionDrag} onPointerMove={moveSelectionDrag}
            onPointerUp={finishSelectionDrag} onPointerCancel={finishSelectionDrag}
            onDragStartCapture={(event) => { if (canSelect) event.preventDefault(); }}
            onClickCapture={(event) => {
              if (selectionDrag.current?.moved) {
                selectionDrag.current = null; event.preventDefault();
                event.stopPropagation();
              } else selectModifiedClick(event);
            }}>
            {filteredItems.map((item, index) => (
              <GridCell
                key={`${item.content_sha256}-${index}`}
                item={item}
                summary={summaries[item.content_sha256]}
                selection={imageSelection(item)}
                checked={canSelect === true && checkedHashes.has(item.content_sha256)}
                onOpen={() => setLightboxIndex(index)}
              />
            ))}
            {marquee && <div className="hub-image-selection-marquee" data-testid="image-selection-marquee"
              aria-hidden style={marquee} />}
          </div>
        )}

        {items.length > 0 && view === "table" && (
          <div className="dataset-viewer-scroll">
            <table className="dataset-viewer-table">
              <thead>
                <tr>
                  {canSelect && <th className="hub-image-selection-column" aria-label={translate("Chọn ảnh")} />}
                  <th className="row-number">#</th>
                  <th>{audioView ? translate("File") : translate("Ảnh")}</th>
                  <th>{translate("Tên file")}</th>
                  <th>{translate("Nhãn")}</th>
                  <th>{translate("Trạng thái")}</th>
                  <th>{audioView ? translate("Thời lượng") : translate("Kích thước")}</th>
                  <th>{translate("Định dạng")}</th>
                  <th>{translate("Nguồn")}</th>
                  {synthetic && <th>{translate("Synthetic")}</th>}
                  <th>{translate("Dung lượng")}</th>
                  <th>sha256</th>
                </tr>
              </thead>
              <tbody>
                {filteredItems.map((item, index) => (
                  <tr key={item.content_sha256} data-image-hash={item.content_sha256} onClickCapture={
                    selectModifiedClick}
                  className={canSelect && checkedHashes.has(item.content_sha256) ? "hub-image-selected" : undefined}>
                    {canSelect && <td className="hub-image-selection-column">{imageSelection(item)}</td>}
                    <td className="row-number">{index}</td>
                    <td>
                      <LazyThumbnail item={item} onOpen={() => setLightboxIndex(index)} />
                    </td>
                    <td className="dataset-file-name" title={displayPath(item)}>
                      <button type="button" className="hub-image-file-link" data-testid={
                        `image-open-${item.content_sha256}`} onClick={() => setLightboxIndex(index)}>{
                          item.original_name}</button>
                    </td>
                    <td>{summaries[item.content_sha256]?.label_count ?? "—"}</td>
                    <td><ImageStatus summary={summaries[item.content_sha256]} /></td>
                    <td className="dataset-nowrap">{mediaSize(item)}</td>
                    <td><span className="dataset-value-pill">{item.mime}</span></td>
                    <td><span className="dataset-value-pill">{item.source_system}</span></td>
                    {synthetic && <td><SyntheticCaption item={item} /></td>}
                    <td className="dataset-nowrap">{formatBytes(item.size_bytes)}</td>
                    <td className="dataset-hash" title={item.content_sha256}>
                      {item.content_sha256.slice(0, 12)}…
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {items.length > 0 && <div className="viewer-pagination" data-testid="viewer-pagination">
          <div className="viewer-pagination-summary">
            <span data-testid="viewer-visible-count">{`${translate("Đang hiển thị")} `}<strong>{filteredItems.length}</strong>{` ${translate("ảnh")}`}</span>
            <small>{activeQuery.hasNextPage || activeQuery.data?.pageParams[0] !== null ?
              translate("Tối đa 180 ảnh mỗi lượt.") : translate("Đã tải hết ảnh.")}</small>
          </div>
          <div className="viewer-pagination-actions">
            {activeQuery.data && activeQuery.data.pageParams[0] !== null && (
              <Button icon={<ArrowUpToLine size={15} aria-hidden />} data-testid="viewer-return-first"
                disabled={loading} onClick={() => {
                  void client.resetQueries({
                    queryKey: ["dataset", user?.user_id, datasetId, isLive ? "assets" : "members"],
                  });
                }}>{translate("Về đầu danh sách")}</Button>
            )}
            {activeQuery.hasNextPage && <Button type="primary" icon={<ArrowDown size={15} aria-hidden />}
              data-testid={isLive ? "viewer-live-next" : "viewer-frozen-next"} loading={loading} disabled={loading}
              onClick={() => { void activeQuery.fetchNextPage(); }}>
              {loading ? translate("Đang tải...") : translate("Xem thêm")}
            </Button>}
          </div>
        </div>}

        {lightboxIndex !== null && filteredItems[lightboxIndex]?.kind === "audio" && <AudioInspector
          key={`${filteredItems[lightboxIndex].content_sha256}:${versionName}`}
          datasetId={datasetId} item={filteredItems[lightboxIndex]} version={versionName} versions={versions}
          onClose={() => setLightboxIndex(null)} onPrevious={lightboxIndex > 0 ? () => setLightboxIndex(
            lightboxIndex - 1) : null}
          onNext={lightboxIndex < filteredItems.length - 1 ? () => setLightboxIndex(lightboxIndex + 1) : null}
          onUpdated={() => { refreshAssets(); onUpdated(); }} />}
        {lightboxIndex !== null && filteredItems[lightboxIndex] && filteredItems[lightboxIndex].kind !== "audio" &&
          <ImageInspector
            key={`${filteredItems[lightboxIndex].content_sha256}:${versionName}`}
            datasetId={datasetId} item={filteredItems[lightboxIndex]} version={versionName} versions={versions}
            onClose={() => setLightboxIndex(null)} onPrevious={lightboxIndex > 0 ? () => setLightboxIndex(
              lightboxIndex - 1) : null}
            onNext={lightboxIndex < filteredItems.length - 1 ? () => setLightboxIndex(lightboxIndex + 1) : null}
            onAssignment={onAssignment} onUpdated={() => { refreshAssets(); onUpdated(); }} />}

      </>}
    </section>
  );
}
