import DocumentsView from "./DocumentsView";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import { FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, getVersionMembers, listDatasetVersions, searchAssets, getWorkspaceSummary, getWorkingState } from "../../api/client";
import type { AliasItem, SearchRequest, VersionResponse, ImageSummary, WorkingState } from "../../api/types";
import { useAuthenticatedThumbnail } from "../../api/useAuthenticatedThumbnail";
import type { VersionContext } from "../versionContext";
import ImageInspector from "../workspace/ImageInspector";
import UpdateDatasetDialog from "../workspace/UpdateDatasetDialog";
import CompareVersionsDialog from "./CompareVersionsDialog";
import { Button } from "antd";
import "../workspace/data-workspace.css";
import { LayoutGrid, Rows3, FileStack } from "lucide-react";
import { cn } from "../../lib/utils";
import { ListSkeleton, Skeleton } from "../../components/ui/skeleton";

const IMAGE_STATUS = { unlabeled: "Chưa gán nhãn", in_progress: "Đang làm", pending: "Chưa duyệt", accepted: "Đã duyệt" };
function ImageStatus({ summary }: { summary: ImageSummary | undefined }) {
  return <span className={`hub-image-status ${summary?.status ?? "loading"}`}>{summary ? IMAGE_STATUS[summary.status] : "Đang tải…"}</span>;
}

type SplitName = "train" | "val" | "test";

const VERSION_SPLITS: Array<{ key: SplitName; label: string }> = [
  { key: "train", label: "Train" },
  { key: "val", label: "Val" },
  { key: "test", label: "Test" },
];

function defaultVersionSplit(version: VersionResponse | undefined): SplitName | null {
  if (!version) return null;
  return VERSION_SPLITS.find((split) => (version.split_counts[split.key] ?? 0) > 0)?.key ?? null;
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

function LazyThumbnail({ item, onOpen }: { item: AliasItem; onOpen: () => void }) {
  const container = useRef<HTMLElement>(null);
  const [visible, setVisible] = useState(false);
  const thumbnail = useAuthenticatedThumbnail(visible ? item.content_sha256 : null);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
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
      title={`Xem ${item.original_name}`}
      aria-label={`Xem ${item.original_name}`}
    >
      {thumbnail.src !== null ? (
        <img src={thumbnail.src} alt={item.original_name} decoding="async" loading="lazy" />
      ) : (
        <span className="dataset-image-placeholder" title={thumbnail.error ?? undefined}>
          {thumbnail.error === null ? "IMG" : "ERR"}
        </span>
      )}
    </button>
  );
}

/* Ô trong chế độ lưới: ảnh lớn hơn nhiều so với thumbnail 40px của bảng,
   nên soát nội dung bằng mắt nhanh hơn hẳn. Tên file nằm dưới, cắt bớt. */
function GridCell({ item, summary, onOpen }: { item: AliasItem; summary: ImageSummary | undefined; onOpen: () => void }) {
  return (
    <figure className="dh-grid-cell">
      <LazyThumbnail item={item} onOpen={onOpen} />
      <figcaption title={item.original_name}>{item.original_name}</figcaption>
      <div className="hub-grid-label-state"><ImageStatus summary={summary} /><span>{summary?.label_count ?? "—"} nhãn</span></div>
    </figure>
  );
}

export default function ViewerTab({
  datasetId,
  totalRows,
  versionContext,
  onVersionContextChange,
  onAssignment,
  onUpdated,
}: {
  datasetId: string;
  totalRows: number;
  versionContext: VersionContext;
  onVersionContextChange: (next: VersionContext) => void;
  onAssignment: () => void;
  onUpdated: () => void;
}) {
  const [updating, setUpdating] = useState(false);
  const [workingDiff, setWorkingDiff] = useState(false);
  const [working, setWorking] = useState<WorkingState | null>(null);
  useEffect(() => {
    let active = true;
    getWorkingState(datasetId).then((value) => { if (active) setWorking(value); })
      .catch((reason) => { if (active) setError(String(reason)); });
    return () => { active = false; };
  }, [datasetId, updating]);
  const [items, setItems] = useState<AliasItem[]>([]);
  const [query, setQuery] = useState("");
  const [mime, setMime] = useState("");
  const [sourceSystem, setSourceSystem] = useState("");
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [frozenNextCursor, setFrozenNextCursor] = useState<number | null>(null);
  const [frozenMemberCount, setFrozenMemberCount] = useState<number | null>(null);
  const [frozenSplit, setFrozenSplit] = useState<SplitName | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Bảng để soát metadata, lưới để soát nội dung ảnh — hai việc khác nhau
  // nên để người dùng chọn, ghi nhớ trong phiên qua localStorage.
  const [view, setView] = useState<"table" | "grid" | "documents">(() => {
    try {
      return localStorage.getItem("dh-viewer-mode") === "grid" ? "grid" : "table";
    } catch {
      return "table";
    }
  });
  const [summaries, setSummaries] = useState<Record<string, ImageSummary>>({});
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedHash, setSelectedHash] = useState<string | null>(null);

  useEffect(() => {
    try {
      localStorage.setItem("dh-viewer-mode", view);
    } catch {
      // Chế độ riêng tư / chặn site data: bỏ qua, chỉ mất ghi nhớ.
    }
  }, [view]);
  const [searched, setSearched] = useState(false);
  const [versions, setVersions] = useState<VersionResponse[]>([]);
  const [versionsError, setVersionsError] = useState<string | null>(null);
  const loadRequestId = useRef(0);

  const isLive = versionContext.kind === "live";
  const versionName = versionContext.kind === "frozen" ? versionContext.dataset_version : null;
  useEffect(() => {
    let active = true;
    setSummaryError(null);
    async function loadSummaries(): Promise<void> {
      try {
        const chunks = Array.from({ length: Math.ceil(items.length / 60) }, (_, index) => items.slice(index * 60, (index + 1) * 60));
        const rows = (await Promise.all(chunks.map((chunk) => getWorkspaceSummary(datasetId, chunk.map((item) => item.content_sha256), versionName)))).flat();
        if (active) setSummaries(Object.fromEntries(rows.map((row) => [row.content_sha256, row])));
      } catch (reason) { if (active) setSummaryError(String(reason)); }
    }
    void loadSummaries();
    return () => { active = false; };
  }, [datasetId, items, versionName]);
  const filteredItems = statusFilter ? items.filter((item) => summaries[item.content_sha256]?.status === statusFilter) : items;
  const selectedIndex = filteredItems.findIndex((item) => item.content_sha256 === selectedHash);
  const lightboxIndex = selectedIndex < 0 ? null : selectedIndex;
  function setLightboxIndex(index: number | null): void { setSelectedHash(index === null ? null : filteredItems[index].content_sha256); }
  useEffect(() => { setSelectedHash(null); setSummaries({}); }, [datasetId, versionName]);



  useEffect(() => {
    listDatasetVersions(datasetId)
      .then((rows) => {
        setVersions(rows);
        setVersionsError(null);
      })
      .catch((err) =>
        setVersionsError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err)),
      );
  }, [datasetId]);

  async function runLiveSearch(cursor: string | null, append: boolean) {
    const requestId = ++loadRequestId.current;
    setLoading(true);
    setError(null);
    const body: SearchRequest = {
      dataset_id: datasetId,
      query: query.trim(),
      mime: mime.trim() || null,
      source_system: sourceSystem.trim() || null,
      limit: 60,
      cursor,
    };
    try {
      const response = await searchAssets(body);
      if (requestId !== loadRequestId.current) return;
      setItems((previous) =>
        uniqueAssets(append ? [...previous, ...response.items] : response.items),
      );
      setNextCursor(response.next_cursor);
      setSearched(true);
    } catch (err) {
      if (requestId !== loadRequestId.current) return;
      const message = err instanceof ApiError ? `${err.status}: ${err.message}` : String(err);
      setError(message);
    } finally {
      if (requestId === loadRequestId.current) setLoading(false);
    }
  }

  async function runFrozenLoad(cursor: number | null, append: boolean) {
    if (versionContext.kind !== "frozen") return;
    const requestId = ++loadRequestId.current;
    setLoading(true);
    setError(null);
    try {
      const response = await getVersionMembers(datasetId, versionContext.dataset_version, {
        cursor,
        limit: 60,
        split: frozenSplit ?? undefined,
      });
      if (requestId !== loadRequestId.current) return;
      // Server đã dedup theo content_sha256 (DISTINCT ON) trước khi cắt
      // trang — không chạy uniqueAssets() ở đây, dedup lại lần nữa ở client
      // có thể làm một trang trông như thiếu item so với limit.
      setItems((previous) => (append ? [...previous, ...response.items] : response.items));
      setFrozenNextCursor(response.next_cursor);
      setFrozenMemberCount(response.member_count);
      setSearched(true);
    } catch (err) {
      if (requestId !== loadRequestId.current) return;
      const message = err instanceof ApiError ? `${err.status}: ${err.message}` : String(err);
      setError(message);
    } finally {
      if (requestId === loadRequestId.current) setLoading(false);
    }
  }

  useEffect(() => {
    setItems([]);
    setSearched(false);
    setError(null);
    setFrozenMemberCount(null);
    if (versionContext.kind === "live") {
      void runLiveSearch(null, false);
    } else {
      void runFrozenLoad(null, false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId, versionContext.kind, versionContext.kind === "frozen" ? versionContext.dataset_version : null, frozenSplit]);

  useEffect(() => {
    if (!isLive || query.trim() || mime.trim() || sourceSystem.trim()) return;
    const refresh = () => {
      if (document.visibilityState !== "visible") return;
      const requestId = ++loadRequestId.current;
      searchAssets({
        dataset_id: datasetId,
        query: "",
        mime: null,
        source_system: null,
        limit: 60,
        cursor: null,
      })
        .then((response) => {
          if (requestId !== loadRequestId.current) return;
          setItems(uniqueAssets(response.items));
          setNextCursor(response.next_cursor);
          setSearched(true);
          setError(null);
        })
        .catch((err) => {
          if (requestId !== loadRequestId.current) return;
          setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
        })
        .finally(() => {
          if (requestId === loadRequestId.current) setLoading(false);
        });
    };
    const timer = window.setInterval(refresh, 30000);
    window.addEventListener("focus", refresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [datasetId, isLive, mime, query, sourceSystem]);

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (isLive) void runLiveSearch(null, false);
  }

  const selectedVersion = versions.find(
    (version) => versionContext.kind === "frozen" && version.dataset_version === versionContext.dataset_version,
  );
  const configuredSplitCount = frozenSplit === null
    ? selectedVersion?.member_count ?? 0
    : selectedVersion?.split_counts[frozenSplit] ?? 0;
  const hasConfiguredSplits = selectedVersion !== undefined && defaultVersionSplit(selectedVersion) !== null;
  const displayTotal = isLive ? totalRows : (frozenMemberCount ?? configuredSplitCount);

  useEffect(() => {
    if (!selectedVersion) return;
    setFrozenSplit(defaultVersionSplit(selectedVersion));
  }, [selectedVersion]);

  // Bộ lọc chuyên sâu mặc định gập; tự mở nếu đang có giá trị, để người
  // dùng không mất dấu bộ lọc mình đã đặt.
  const advancedCount = (sourceSystem ? 1 : 0) + (mime ? 1 : 0);
  const [advancedOpen, setAdvancedOpen] = useState(false);

  return (
    <section className="dataset-viewer" aria-label="Dataset rows">
      <DatasetTabHeader title="Dữ liệu" description=""
        actions={<span className="hub-tab-count">{displayTotal.toLocaleString()} ảnh</span>} />
      {isLive && <div className="hub-workspace-actions">
        {working?.can_edit && <Button data-testid="workspace-update-open" onClick={() => setUpdating(true)}>{working?.reverting_to?.startsWith("@update/") ? "Tiếp tục cập nhật" : "Cập nhật ảnh và nhãn"}</Button>}
        <Button data-testid="workspace-diff-open" disabled={!working} onClick={() => setWorkingDiff(true)}>So sánh phiên bản</Button>
      </div>}
      {updating && <UpdateDatasetDialog datasetId={datasetId} removeHash={null} onClose={() => setUpdating(false)}
        onUpdated={() => { setUpdating(false); void runLiveSearch(null, false); onUpdated(); }} />}
      {workingDiff && working && <CompareVersionsDialog datasetId={datasetId} versionA={working.base_version} versionB={null} onClose={() => setWorkingDiff(false)} />}
      <div className="viewer-bar">
      <div className="dataset-viewer-config">
        <div>
          <span>Phiên bản</span>
          <select
            className="version-select" aria-label="Phiên bản dữ liệu" data-testid="viewer-version"
            value={isLive ? "live" : versionContext.dataset_version}
            onChange={(event) => {
              const value = event.target.value;
              const nextVersion = versions.find((version) => version.dataset_version === value);
              if (value !== "live" && view === "documents") setView("table");
              setFrozenSplit(defaultVersionSplit(nextVersion));
              onVersionContextChange(
                value === "live" ? { kind: "live" } : { kind: "frozen", dataset_version: value },
              );
            }}
          >
            <option value="live">Bản đang làm</option>
            {versions.map((version) => (
              <option key={version.dataset_version} value={version.dataset_version}>
                {version.dataset_version} ({version.member_count.toLocaleString()} ảnh)
              </option>
            ))}
          </select>
          <small>{displayTotal.toLocaleString()} ảnh</small>
        </div>
        {isLive ? (
          <div>
            <span>Split (1)</span>
            <strong>all</strong>
            <small>{displayTotal.toLocaleString()} ảnh</small>
          </div>
        ) : hasConfiguredSplits ? (
          <div className="dataset-split-config">
            <span>Split</span>
            <div className="dataset-split-picker" role="group" aria-label="Chọn split dữ liệu">
              {VERSION_SPLITS.map((split) => {
                const count = selectedVersion?.split_counts[split.key] ?? 0;
                return (
                  <button
                    type="button"
                    key={split.key}
                    className={frozenSplit === split.key ? "active" : ""}
                    onClick={() => setFrozenSplit(split.key)}
                    disabled={count === 0}
                    aria-pressed={frozenSplit === split.key}
                  >
                    <span>{split.label}</span>
                    <small>{count.toLocaleString()}</small>
                  </button>
                );
              })}
            </div>
            <small>{displayTotal.toLocaleString()} ảnh</small>
          </div>
        ) : (
          <div>
            <span>Split</span>
            <strong>all</strong>
            <small>{displayTotal.toLocaleString()} ảnh</small>
          </div>
        )}
      </div>

      <div className="viewer-controls">
        <div className="dh-view-switch" role="group" aria-label="Kiểu hiển thị">
          {([
            { key: "table" as const, label: "Bảng", Icon: Rows3 },
            { key: "grid" as const, label: "Lưới", Icon: LayoutGrid },
            ...(isLive ? [{ key: "documents" as const, label: "Tài liệu", Icon: FileStack }] : []),
          ]).map(({ key, label, Icon }) => (
            <button
              key={key}
              type="button"
              data-testid={`viewer-mode-${key}`}
              onClick={() => setView(key)}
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
            placeholder="Tên file..."
            aria-label="Tìm theo tên file" data-testid="viewer-search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <button
            type="button"
            className={`viewer-more${advancedOpen || advancedCount > 0 ? " on" : ""}`}
            onClick={() => setAdvancedOpen((open) => !open)}
            data-testid="viewer-filter-toggle" aria-expanded={advancedOpen}
            aria-controls="viewer-advanced"
          >
            Lọc
            {advancedCount > 0 && <span className="viewer-more-count">{advancedCount}</span>}
          </button>
          <button className="btn btn-primary" type="submit" disabled={loading}>
            {loading ? "Đang tìm..." : "Tìm"}
          </button>
          <div className="viewer-advanced" id="viewer-advanced" hidden={!advancedOpen}>
            <input
              placeholder="source_system"
              aria-label="Lọc theo source system"
              value={sourceSystem}
              onChange={(event) => setSourceSystem(event.target.value)}
            />
            <input
              placeholder="mime (image/jpeg)"
              aria-label="Lọc theo MIME type"
              value={mime}
              onChange={(event) => setMime(event.target.value)}
            />
          </div>
        </form>}
        </div>
      </div>

      {view === "documents" ? <DocumentsView key={datasetId} datasetId={datasetId} versions={versions} onAssignment={onAssignment} onUpdated={onUpdated} /> : <>
      <div className="hub-data-status-filter"><label htmlFor="viewer-label-status">Trạng thái nhãn</label>
        <select id="viewer-label-status" data-testid="viewer-label-status" value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value); setLightboxIndex(null); }}>
          <option value="">Tất cả ảnh đã tải ({items.length})</option>{Object.entries(IMAGE_STATUS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select><span>{versionName ? "Phiên bản chỉ xem" : "Lưu trong CVAT → đồng bộ bản đang làm"}</span></div>
      {summaryError && <div className="error-banner" role="alert">Không tải được trạng thái nhãn: {summaryError}</div>}
      {statusFilter && filteredItems.length === 0 && <div className="empty-state">Không có ảnh khớp trạng thái trong các ảnh đã tải.</div>}
      {versionsError !== null && (
        <div className="error-banner">Không tải được danh sách version: {versionsError}</div>
      )}

      {error && (
        <div className="error-banner">
          Lỗi gọi {isLive ? "/v1/assets/search" : "/v1/versions/.../members"}: {error}
        </div>
      )}

      {searched && items.length === 0 && !error && (
        <div className="empty-state">
          {isLive ? "Không tìm thấy ảnh nào cho dataset này." : `Split ${frozenSplit} không có ảnh.`}
        </div>
      )}

      {!searched && loading && !error && (
        view === "grid" ? (
          <div className="dh-grid" role="status" aria-busy="true" aria-label="Đang tải ảnh">
            {Array.from({ length: 12 }).map((_, i) => (
              <div key={i} className="dh-grid-cell">
                <Skeleton style={{ height: 160, borderRadius: "var(--radius-md)" }} />
                <Skeleton className="h-2.5" style={{ width: `${60 + ((i * 11) % 30)}%` }} />
              </div>
            ))}
          </div>
        ) : (
          <ListSkeleton rows={6} height={52} label="Đang tải dữ liệu" />
        )
      )}

      {items.length > 0 && view === "grid" && (
        <div className="dh-grid">
          {filteredItems.map((item, index) => (
            <GridCell
              key={`${item.content_sha256}-${index}`}
              item={item}
              summary={summaries[item.content_sha256]}
              onOpen={() => setLightboxIndex(index)}
            />
          ))}
        </div>
      )}

      {items.length > 0 && view === "table" && (
        <div className="dataset-viewer-scroll">
          <table className="dataset-viewer-table">
              <thead>
                <tr>
                  <th className="row-number">#</th>
                  <th>Ảnh</th>
                  <th>Tên file</th>
                  <th>Nhãn</th>
                  <th>Trạng thái</th>
                  <th>Kích thước</th>
                  <th>Định dạng</th>
                  <th>Nguồn</th>
                  <th>Dung lượng</th>
                  <th>sha256</th>
                </tr>
              </thead>
              <tbody>
                {filteredItems.map((item, index) => (
                  <tr key={item.content_sha256}>
                    <td className="row-number">{index}</td>
                    <td>
                      <LazyThumbnail item={item} onOpen={() => setLightboxIndex(index)} />
                    </td>
                    <td className="dataset-file-name" title={displayPath(item)}>
                      <button type="button" className="hub-image-file-link" data-testid={`image-open-${item.content_sha256}`} onClick={() => setLightboxIndex(index)}>{item.original_name}</button>
                    </td>
                    <td>{summaries[item.content_sha256]?.label_count ?? "—"}</td>
                    <td><ImageStatus summary={summaries[item.content_sha256]} /></td>
                    <td className="dataset-nowrap">
                      {item.width} × {item.height}
                    </td>
                    <td><span className="dataset-value-pill">{item.mime}</span></td>
                    <td><span className="dataset-value-pill">{item.source_system}</span></td>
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

      {isLive && nextCursor && (
        <div className="load-more-row">
          <button className="btn" onClick={() => runLiveSearch(nextCursor, true)} disabled={loading}>
            {loading ? "Đang tải..." : "Xem thêm"}
          </button>
        </div>
      )}
      {!isLive && frozenNextCursor != null && (
        <div className="load-more-row">
          <button className="btn" onClick={() => runFrozenLoad(frozenNextCursor, true)} disabled={loading}>
            {loading ? "Đang tải..." : "Xem thêm"}
          </button>
        </div>
      )}

      {lightboxIndex !== null && filteredItems[lightboxIndex] && <ImageInspector
        key={`${filteredItems[lightboxIndex].content_sha256}:${versionName}`}
        datasetId={datasetId} item={filteredItems[lightboxIndex]} version={versionName} versions={versions}
        onClose={() => setLightboxIndex(null)} onPrevious={lightboxIndex > 0 ? () => setLightboxIndex(lightboxIndex - 1) : null}
        onNext={lightboxIndex < filteredItems.length - 1 ? () => setLightboxIndex(lightboxIndex + 1) : null}
        onAssignment={onAssignment} onUpdated={() => { void runLiveSearch(null, false); onUpdated(); }} />}

      </>}
    </section>
  );
}
