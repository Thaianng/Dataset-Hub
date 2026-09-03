import { FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, getVersionMembers, listDatasetVersions, searchAssets } from "../../api/client";
import type { AliasItem, SearchRequest, VersionResponse } from "../../api/types";
import { useAuthenticatedThumbnail } from "../../api/useAuthenticatedThumbnail";
import type { VersionContext } from "../versionContext";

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

function LazyThumbnail({ item }: { item: AliasItem }) {
  const container = useRef<HTMLAnchorElement>(null);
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
    <a
      ref={container}
      className="dataset-image-preview"
      href={item.url}
      target="_blank"
      rel="noreferrer"
      title={`Mở ảnh gốc ${item.original_name}`}
      aria-label={`Mở ảnh gốc ${item.original_name}`}
    >
      {thumbnail.src !== null ? (
        <img
          src={thumbnail.src}
          alt={item.original_name}
          decoding="async"
        />
      ) : (
        <span
          className="dataset-image-placeholder"
          title={thumbnail.error ?? undefined}
        >
          {thumbnail.error === null ? "IMG" : "ERR"}
        </span>
      )}
    </a>
  );
}

export default function ViewerTab({
  datasetId,
  totalRows,
  versionContext,
  onVersionContextChange,
}: {
  datasetId: string;
  totalRows: number;
  versionContext: VersionContext;
  onVersionContextChange: (next: VersionContext) => void;
}) {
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
  const [searched, setSearched] = useState(false);
  const [versions, setVersions] = useState<VersionResponse[]>([]);
  const [versionsError, setVersionsError] = useState<string | null>(null);
  const loadRequestId = useRef(0);

  const isLive = versionContext.kind === "live";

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

  return (
    <section className="dataset-viewer" aria-label="Dataset rows">
      <header className="dataset-viewer-head">
        <div>
          <strong><span aria-hidden="true">▦</span> Dataset Viewer</strong>
          <span>Preview rows and inspect stored image metadata</span>
        </div>
        <div className="dataset-viewer-actions">
          <span className="dataset-viewer-count">
            {items.length} of {displayTotal.toLocaleString()} rows
          </span>
          <button type="button" className="viewer-action" disabled>
            API
          </button>
          <button type="button" className="viewer-action" disabled>
            Embed
          </button>
        </div>
      </header>

      <div className="dataset-viewer-config">
        <div>
          <span>Version</span>
          <select
            className="version-select"
            value={isLive ? "live" : versionContext.dataset_version}
            onChange={(event) => {
              const value = event.target.value;
              const nextVersion = versions.find((version) => version.dataset_version === value);
              setFrozenSplit(defaultVersionSplit(nextVersion));
              onVersionContextChange(
                value === "live" ? { kind: "live" } : { kind: "frozen", dataset_version: value },
              );
            }}
          >
            <option value="live">Live (mới nhất)</option>
            {versions.map((version) => (
              <option key={version.dataset_version} value={version.dataset_version}>
                {version.dataset_version} ({version.member_count.toLocaleString()} ảnh)
              </option>
            ))}
          </select>
          <small>{displayTotal.toLocaleString()} rows</small>
        </div>
        {isLive ? (
          <div>
            <span>Split (1)</span>
            <strong>all</strong>
            <small>{displayTotal.toLocaleString()} rows</small>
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
            <small>{displayTotal.toLocaleString()} rows</small>
          </div>
        ) : (
          <div>
            <span>Split</span>
            <strong>all</strong>
            <small>{displayTotal.toLocaleString()} rows</small>
          </div>
        )}
      </div>

      {versionsError !== null && (
        <div className="error-banner">Không tải được danh sách version: {versionsError}</div>
      )}

      {isLive && (
        <form className="viewer-toolbar" onSubmit={onSubmit}>
          <input
            placeholder="Tên file..."
            aria-label="Tìm theo tên file"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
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
          <button className="btn btn-primary" type="submit" disabled={loading}>
            {loading ? "Đang tìm..." : "Tìm"}
          </button>
        </form>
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
        <div className="empty-state">Đang tải dữ liệu…</div>
      )}

      {items.length > 0 && (
        <div className="dataset-viewer-scroll">
          <table className="dataset-viewer-table">
              <thead>
                <tr>
                  <th className="row-number">#</th>
                  <th>image</th>
                  <th>file_name</th>
                  <th>path</th>
                  <th>size</th>
                  <th>mime</th>
                  <th>source</th>
                  <th>bytes</th>
                  <th>sha256</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item, index) => (
                  <tr key={item.content_sha256}>
                    <td className="row-number">{index}</td>
                    <td>
                      <LazyThumbnail item={item} />
                    </td>
                    <td className="dataset-file-name" title={item.original_name}>
                      {item.original_name}
                    </td>
                    <td className="dataset-path" title={displayPath(item)}>
                      {displayPath(item)}
                    </td>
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
    </section>
  );
}
