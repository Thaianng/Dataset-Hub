import { useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  cancelPrelabelRun,
  getPrelabelRun,
  getVersionManifest,
  listDatasetVersions,
  listPrelabelRuns,
  searchAnnotationRows,
  searchAnnotationSets,
  searchVersionAnnotationRows,
  startPrelabelRun,
} from "../../api/client";
import type {
  AnnotationRowsResponse,
  AnnotationSetResponse,
  AnnotationSetSnapshotEntry,
  JsonValue,
  PrelabelRunResponse,
  VersionResponse,
} from "../../api/types";
import { useAuthenticatedThumbnail } from "../../api/useAuthenticatedThumbnail";
import { Icon } from "../../components/hf/icons";
import type { VersionContext } from "../versionContext";

interface AnnotationTypeGroup {
  key: string;
  task: string;
  annotationFormat: string;
  sets: AnnotationSetResponse[];
  assetCount: number;
}

interface SnapshotTypeGroup {
  key: string;
  task: string;
  annotationFormat: string;
  entries: Array<[string, AnnotationSetSnapshotEntry]>;
  assetCount: number;
}

type SplitName = "train" | "val" | "test";

interface AnnotationViewData {
  context: VersionContext;
  items: AnnotationSetResponse[];
  snapshot: Record<string, AnnotationSetSnapshotEntry>;
  splitCounts: Record<string, number>;
}

const VERSION_SPLITS: Array<{ key: SplitName; label: string }> = [
  { key: "train", label: "Train" },
  { key: "val", label: "Val" },
  { key: "test", label: "Test" },
];

const PRELABEL_STATUS_LABEL: Record<PrelabelRunResponse["status"], string> = {
  pending: "Đang chờ xử lý",
  running: "Đang nhận diện nhãn",
  merging: "Đang tạo version",
  done: "Hoàn tất",
  failed: "Thất bại",
  cancelled: "Đã dừng",
};

function defaultVersionSplit(version: VersionResponse | undefined): SplitName | null {
  if (!version) return null;
  return VERSION_SPLITS.find((split) => (version.split_counts[split.key] ?? 0) > 0)?.key ?? null;
}

function isSuperseded(item: AnnotationSetResponse, all: AnnotationSetResponse[]): boolean {
  return all.some((other) => other.supersedes === item.annotation_set_id);
}

function annotationSetRevision(items: AnnotationSetResponse[]): string {
  return items.map((item) => item.annotation_set_id).sort().join(":");
}

function groupAnnotationSets(items: AnnotationSetResponse[]): AnnotationTypeGroup[] {
  const grouped = new Map<string, AnnotationTypeGroup>();
  items.forEach((item) => {
    const key = `${item.task}:${item.annotation_format}`;
    const existing = grouped.get(key);
    if (existing) {
      existing.sets.push(item);
      existing.assetCount = new Set(existing.sets.flatMap((annotationSet) => annotationSet.assets)).size;
      return;
    }
    grouped.set(key, {
      key,
      task: item.task,
      annotationFormat: item.annotation_format,
      sets: [item],
      assetCount: new Set(item.assets).size,
    });
  });
  return Array.from(grouped.values()).sort((left, right) => left.key.localeCompare(right.key));
}

function groupSnapshot(snapshot: Record<string, AnnotationSetSnapshotEntry>): SnapshotTypeGroup[] {
  const grouped = new Map<string, SnapshotTypeGroup>();
  const effectiveEntries: Array<[string, AnnotationSetSnapshotEntry]> = [];
  const latestPrelabel = new Map<string, [string, AnnotationSetSnapshotEntry]>();
  Object.entries(snapshot).forEach(([annotationSetId, entry]) => {
    const isPrelabel = entry.source_system === "idp-prelabel" || (
      entry.source_system === undefined && entry.original_name?.startsWith("prelabel-") === true
    );
    if (!isPrelabel) {
      effectiveEntries.push([annotationSetId, entry]);
      return;
    }
    const key = `${entry.task}:${entry.annotation_format}`;
    const previous = latestPrelabel.get(key);
    const currentSortKey = `${entry.created_at ?? ""}:${annotationSetId}`;
    const previousSortKey = previous === undefined
      ? null
      : `${previous[1].created_at ?? ""}:${previous[0]}`;
    if (previousSortKey === null || currentSortKey > previousSortKey) {
      latestPrelabel.set(key, [annotationSetId, entry]);
    }
  });
  effectiveEntries.push(...latestPrelabel.values());
  effectiveEntries.forEach(([annotationSetId, entry]) => {
    const key = `${entry.task}:${entry.annotation_format}`;
    const existing = grouped.get(key);
    if (existing) {
      existing.entries.push([annotationSetId, entry]);
      existing.assetCount += entry.asset_reference_count ?? 0;
      return;
    }
    grouped.set(key, {
      key,
      task: entry.task,
      annotationFormat: entry.annotation_format,
      entries: [[annotationSetId, entry]],
      assetCount: entry.asset_reference_count ?? 0,
    });
  });
  return Array.from(grouped.values()).sort((left, right) => left.key.localeCompare(right.key));
}

function AnnotationThumbnail({ hash, name }: { hash: string | null; name: string }) {
  const container = useRef<HTMLSpanElement>(null);
  const [visible, setVisible] = useState(false);
  const thumbnail = useAuthenticatedThumbnail(visible ? hash : null);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        setVisible(true);
        observer.disconnect();
      },
      { rootMargin: "80px 0px", threshold: 0.01 },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [hash]);

  if (!hash) {
    return <span className="annotation-thumbnail annotation-thumbnail-empty"><Icon name="image" /></span>;
  }
  return (
    <span
      ref={container}
      className="annotation-thumbnail"
      title={thumbnail.error ?? name}
    >
      {thumbnail.src !== null
        ? <img src={thumbnail.src} alt={name} decoding="async" />
        : thumbnail.error === null
          ? <Icon name="image" />
          : <span className="annotation-thumbnail-error">ERR</span>}
    </span>
  );
}

function isJsonObject(value: JsonValue): value is { [key: string]: JsonValue } {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function summarizeLabel(label: JsonValue): { count: number | null; categories: string[] } {
  if (!isJsonObject(label)) return { count: null, categories: [] };
  const records = Array.isArray(label.annotations)
    ? label.annotations
    : Array.isArray(label.objects)
      ? label.objects
      : null;
  if (records === null) return { count: null, categories: [] };
  const categories = Array.from(new Set(records.flatMap((record) => {
    if (!isJsonObject(record)) return [];
    const value = record.category_name ?? record.label ?? record.class_name;
    return typeof value === "string" && value.length > 0 ? [value] : [];
  }))).slice(0, 3);
  return { count: records.length, categories };
}

function AnnotationRowsTable({
  preview,
  loading,
  error,
}: {
  preview: AnnotationRowsResponse | null;
  loading: boolean;
  error: string | null;
}) {
  if (loading && preview === null) return <div className="annotation-loading">Đang đọc nội dung nhãn...</div>;
  if (error) return <div className="error-banner">Không thể tạo preview: {error}</div>;
  if (!preview || preview.rows.length === 0) {
    return <div className="annotation-loading">Split này không có record nhãn phù hợp.</div>;
  }
  return (
    <>
      {loading && <div className="annotation-row-refresh">Đang cập nhật nội dung nhãn…</div>}
      <div className="annotation-table-wrap">
        <table className="annotation-rows-table">
          <thead><tr><th>#</th><th>Ảnh / record</th><th>Nội dung nhãn</th></tr></thead>
          <tbody>
            {preview.rows.map((row, index) => {
              const reference = row.asset_reference ?? row.original_name;
              const summary = summarizeLabel(row.label);
              return (
                <tr key={`${row.annotation_set_id}:${row.content_sha256 ?? reference}:${index}`}>
                  <td className="annotation-row-number">{index}</td>
                  <td><div className="annotation-asset-cell"><AnnotationThumbnail hash={row.content_sha256} name={reference} /><div><strong title={reference}>{reference}</strong><span>{row.content_sha256 ? `${row.content_sha256.slice(0, 10)}…` : "Chưa khớp ảnh"}</span></div></div></td>
                  <td>
                    <div className="annotation-label-cell">
                      <div className="annotation-label-summary">
                        <strong>{summary.count === null ? "Nhãn JSON" : `${summary.count} đối tượng`}</strong>
                        {summary.categories.map((category) => <span key={category}>{category}</span>)}
                      </div>
                      <details className="annotation-json-details">
                        <summary><span><Icon name="json" /> Xem nội dung JSON</span><small title={row.original_name}>{row.original_name}</small></summary>
                        <pre className="annotation-json">{JSON.stringify(row.label, null, 2)}</pre>
                      </details>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {preview.truncated && <div className="annotation-truncated-note">Đang hiển thị 100 row đầu tiên của split này.</div>}
    </>
  );
}

export default function AnnotationsTab({
  datasetId,
  versionContext,
  onVersionContextChange,
}: {
  datasetId: string;
  versionContext: VersionContext;
  onVersionContextChange: (next: VersionContext) => void;
}) {
  const [viewData, setViewData] = useState<AnnotationViewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedType, setSelectedType] = useState<string | null>(null);
  const [preview, setPreview] = useState<AnnotationRowsResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [frozenSplit, setFrozenSplit] = useState<SplitName | null>(null);
  const [prelabelRun, setPrelabelRun] = useState<PrelabelRunResponse | null>(null);
  const [prelabelStarting, setPrelabelStarting] = useState(false);
  const [prelabelCancelling, setPrelabelCancelling] = useState(false);
  const [prelabelError, setPrelabelError] = useState<string | null>(null);
  const [versions, setVersions] = useState<VersionResponse[] | null>(null);
  const [versionsError, setVersionsError] = useState<string | null>(null);
  const loadRequestId = useRef(0);

  const isLive = versionContext.kind === "live";
  const displayedContext = viewData?.context ?? versionContext;
  const displayedIsLive = displayedContext.kind === "live";
  const items = viewData?.items ?? [];
  const snapshot = viewData?.snapshot ?? {};
  const splitCounts = viewData?.splitCounts ?? {};
  const typeGroups = useMemo(() => groupAnnotationSets(items), [items]);
  const snapshotGroups = useMemo(() => groupSnapshot(snapshot), [snapshot]);
  const selectedGroup = typeGroups.find((group) => group.key === selectedType) ?? null;
  const selectedSnapshotGroup = snapshotGroups.find((group) => group.key === selectedType) ?? null;
  const selectedPreviewTask = displayedIsLive
    ? selectedGroup?.task ?? null
    : selectedSnapshotGroup?.task ?? null;
  const selectedPreviewFormat = displayedIsLive
    ? selectedGroup?.annotationFormat ?? null
    : selectedSnapshotGroup?.annotationFormat ?? null;
  const selectedPreviewRevision = displayedIsLive
    ? selectedGroup?.sets.map((item) => item.annotation_set_id).sort().join(":") ?? ""
    : selectedSnapshotGroup?.entries.map(([annotationSetId]) => annotationSetId).sort().join(":") ?? "";
  const displayedDatasetVersion = displayedContext.kind === "frozen"
    ? displayedContext.dataset_version
    : null;
  const selectedVersion = versions?.find(
    (version) => displayedContext.kind === "frozen" && version.dataset_version === displayedContext.dataset_version,
  );
  const hasConfiguredSplits = selectedVersion !== undefined && defaultVersionSplit(selectedVersion) !== null;

  useEffect(() => {
    let cancelled = false;
    setVersions(null);
    setVersionsError(null);
    listDatasetVersions(datasetId)
      .then((response) => {
        if (cancelled) return;
        setVersions(response);
      })
      .catch((err) => {
        if (!cancelled) {
          setVersionsError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
          setVersions([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [datasetId]);

  function load() {
    const requestId = loadRequestId.current + 1;
    loadRequestId.current = requestId;
    const requestedContext = versionContext;
    setLoading(true);
    setError(null);
    if (requestedContext.kind === "live") {
      searchAnnotationSets({ dataset_id: datasetId, limit: 500, active_only: true })
        .then((response) => {
          if (loadRequestId.current === requestId) {
            setViewData({
              context: requestedContext,
              items: response.items,
              snapshot: {},
              splitCounts: {},
            });
          }
        })
        .catch((err) => {
          if (loadRequestId.current === requestId) {
            setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
          }
        })
        .finally(() => {
          if (loadRequestId.current === requestId) setLoading(false);
        });
      return;
    }
    getVersionManifest(datasetId, requestedContext.dataset_version)
      .then((manifest) => {
        if (loadRequestId.current !== requestId) return;
        const version = versions?.find(
          (item) => item.dataset_version === requestedContext.dataset_version,
        );
        setFrozenSplit(defaultVersionSplit(version));
        setViewData({
          context: requestedContext,
          items: [],
          snapshot: manifest.annotation_sets_snapshot,
          splitCounts: manifest.split_counts,
        });
      })
      .catch((err) => {
        if (loadRequestId.current === requestId) {
          setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
        }
      })
      .finally(() => {
        if (loadRequestId.current === requestId) setLoading(false);
      });
  }

  useEffect(() => {
    if (versions === null || versionsError) return;
    load();
    return () => {
      loadRequestId.current += 1;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId, versions, versionsError, versionContext.kind, versionContext.kind === "frozen" ? versionContext.dataset_version : null]);

  useEffect(() => {
    if (!isLive || versions === null) return;
    let cancelled = false;
    const refresh = () => {
      if (document.visibilityState !== "visible") return;
      Promise.all([
        searchAnnotationSets({ dataset_id: datasetId, limit: 500, active_only: true }),
        listPrelabelRuns(datasetId),
      ])
        .then(([annotationResponse, runs]) => {
          if (cancelled) return;
          setViewData((current) => {
            if (current?.context.kind !== "live") return current;
            if (annotationSetRevision(current.items) === annotationSetRevision(annotationResponse.items)) {
              return current;
            }
            return { ...current, items: annotationResponse.items };
          });
          const active = runs.find(
            (run) => run.status === "pending" || run.status === "running" || run.status === "merging",
          );
          setPrelabelRun(active ?? runs[0] ?? null);
        })
        .catch((err) => {
          if (!cancelled) {
            setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
          }
        });
    };
    const timer = window.setInterval(refresh, 30000);
    window.addEventListener("focus", refresh);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [datasetId, isLive, versions]);

  // Hiện lại run đang chạy dở nếu người dùng rời trang rồi quay lại — chỉ
  // quan tâm live view, snapshot version không có action ghi.
  useEffect(() => {
    if (!isLive) return;
    listPrelabelRuns(datasetId)
      .then((runs) => {
        const active = runs.find(
          (run) => run.status === "pending" || run.status === "running" || run.status === "merging",
        );
        setPrelabelRun(active ?? runs[0] ?? null);
      })
      .catch(() => {
        // Không có run nào hoặc lỗi mạng thoáng qua — không chặn UI chính.
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId, isLive]);

  // Poll trạng thái prelabel run mỗi 3s tới khi done/failed, đúng pattern
  // NewDatasetPage.tsx dùng cho tiến độ NiFi.
  useEffect(() => {
    if (!isLive || !prelabelRun || prelabelRun.status === "done" || prelabelRun.status === "failed" || prelabelRun.status === "cancelled") return;
    const timer = window.setInterval(() => {
      getPrelabelRun(prelabelRun.run_id)
        .then((run) => {
          setPrelabelRun(run);
          if (run.status === "done") {
            load();
            listDatasetVersions(datasetId)
              .then(setVersions)
              .catch((err) => setVersionsError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err)));
          }
        })
        .catch(() => {
          // Lỗi mạng thoáng qua không nên làm gãy polling — thử lại ở tick sau.
        });
    }, 3000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId, isLive, prelabelRun]);

  function handleStartPrelabel() {
    setPrelabelStarting(true);
    setPrelabelError(null);
    startPrelabelRun(datasetId, "ui-user")
      .then(setPrelabelRun)
      .catch((err) => setPrelabelError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err)))
      .finally(() => setPrelabelStarting(false));
  }

  function handleCancelPrelabel() {
    if (!prelabelRun || !prelabelActive) return;
    setPrelabelCancelling(true);
    setPrelabelError(null);
    cancelPrelabelRun(prelabelRun.run_id)
      .then(setPrelabelRun)
      .catch((err) => setPrelabelError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err)))
      .finally(() => setPrelabelCancelling(false));
  }

  useEffect(() => {
    const groups = displayedIsLive ? typeGroups : snapshotGroups;
    if (groups.length === 0) {
      setSelectedType(null);
      setPreview(null);
      return;
    }
    if (!groups.some((group) => group.key === selectedType)) setSelectedType(groups[0].key);
  }, [displayedIsLive, selectedType, snapshotGroups, typeGroups]);

  useEffect(() => {
    if (selectedPreviewTask === null || selectedPreviewFormat === null) return;
    let cancelled = false;
    setPreviewLoading(true);
    setPreviewError(null);
    const request = displayedContext.kind === "live"
      ? searchAnnotationRows({ dataset_id: datasetId, task: selectedPreviewTask, annotation_format: selectedPreviewFormat, limit: 100 })
      : searchVersionAnnotationRows(datasetId, displayedContext.dataset_version, {
          task: selectedPreviewTask,
          annotation_format: selectedPreviewFormat,
          split: frozenSplit,
          limit: 100,
        });
    request
      .then((response) => {
        if (!cancelled) setPreview(response);
      })
      .catch((err) => {
        if (!cancelled) setPreviewError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [
    datasetId,
    frozenSplit,
    displayedIsLive,
    displayedDatasetVersion,
    selectedPreviewFormat,
    selectedPreviewRevision,
    selectedPreviewTask,
  ]);

  if (versions === null || (loading && viewData === null)) return <div className="empty-state">Đang tải dữ liệu nhãn...</div>;
  if (versionsError) return <div className="error-banner">Không thể tải danh sách version: {versionsError}</div>;
  if (error) return <div className="error-banner">Không thể tải {isLive ? "annotation" : "snapshot annotation"}: {error}</div>;

  if (!displayedIsLive) {
    return (
      <section className={`annotations-panel${loading ? " syncing" : ""}`} aria-busy={loading}>
        <header className="annotations-header">
          <div><span className="annotations-eyebrow">Version annotations</span><h2>Nhãn dữ liệu · {displayedContext.kind === "frozen" ? displayedContext.dataset_version : "Live"}</h2><p>Chọn split và loại nhãn để xem từng record.</p></div>
          <div className="annotation-version-controls">
            <label>
              <span>Version</span>
              <select
                className="version-select"
                value={versionContext.kind === "frozen" ? versionContext.dataset_version : "live"}
                onChange={(event) => {
                  if (event.target.value === "live") {
                    onVersionContextChange({ kind: "live" });
                    return;
                  }
                  onVersionContextChange({ kind: "frozen", dataset_version: event.target.value });
                }}
              >
                <option value="live">Live (đang cập nhật)</option>
                {versions.map((version) => (
                  <option key={version.dataset_version} value={version.dataset_version}>
                    {version.dataset_version} ({version.member_count.toLocaleString()} ảnh)
                  </option>
                ))}
              </select>
            </label>
            {hasConfiguredSplits ? (
              <div className="annotation-split-picker dataset-split-picker" role="group" aria-label="Chọn split annotation">
                {VERSION_SPLITS.map((split) => {
                  const count = splitCounts[split.key] ?? 0;
                  return (
                    <button type="button" key={split.key} className={frozenSplit === split.key ? "active" : ""} onClick={() => setFrozenSplit(split.key)} disabled={count === 0} aria-pressed={frozenSplit === split.key}>
                      <span>{split.label}</span><small>{count.toLocaleString()}</small>
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="annotation-all-split">
                <span>Split</span><strong>All</strong><small>{selectedVersion?.member_count.toLocaleString() ?? "0"} ảnh</small>
              </div>
            )}
          </div>
        </header>
        {loading && <div className="annotation-sync-status">Đang chuyển dữ liệu annotation…</div>}
        {snapshotGroups.length === 0 ? (
          <div className="annotation-version-empty">
            <span><Icon name="bbox" /></span>
            <strong>Version này chưa có nhãn</strong>
            <p>Chọn Live hoặc một version khác ở phía trên để tiếp tục xem annotation.</p>
          </div>
        ) : (
          <div className="annotation-explorer">
          <aside className="annotation-type-sidebar" aria-label="Các loại annotation trong version">
            <div className="annotation-sidebar-title"><span>Loại nhãn</span><span>{snapshotGroups.length}</span></div>
            <div className="annotation-type-list">
              {snapshotGroups.map((group) => (
                <button type="button" className={`annotation-type-button${selectedType === group.key ? " active" : ""}`} key={group.key} onClick={() => setSelectedType(group.key)} aria-pressed={selectedType === group.key}>
                  <span className="annotation-type-icon"><Icon name="bbox" /></span>
                  <span className="annotation-type-copy"><strong>{group.task}</strong><span>{group.annotationFormat} · {group.entries.length} set</span></span>
                  <Icon name="arrow" />
                </button>
              ))}
            </div>
          </aside>
          <div className="annotation-preview-panel">
            {selectedSnapshotGroup && <>
              <div className="annotation-preview-header">
                <div><div className="annotation-preview-title"><span>{selectedSnapshotGroup.task}</span><span className="annotation-format-pill">{selectedSnapshotGroup.annotationFormat}</span></div><p>Nội dung nhãn thuộc split {frozenSplit ?? "all"} của version {displayedContext.kind === "frozen" ? displayedContext.dataset_version : "Live"}.</p></div>
                <div className="annotation-preview-stats"><strong>{preview?.total_rows.toLocaleString() ?? "—"}</strong><span>rows</span></div>
              </div>
              <AnnotationRowsTable preview={preview} loading={previewLoading} error={previewError} />
            </>}
          </div>
          </div>
        )}
      </section>
    );
  }

  const prelabelActive =
    prelabelRun !== null &&
    (prelabelRun.status === "pending" || prelabelRun.status === "running" || prelabelRun.status === "merging");
  const prelabelPct =
    prelabelRun && prelabelRun.n_total > 0
      ? Math.round(((prelabelRun.n_done + prelabelRun.n_failed) / prelabelRun.n_total) * 100)
      : 0;

  return (
    <section className={`annotations-panel${loading ? " syncing" : ""}`} aria-busy={loading}>
      <header className="annotations-header">
        <div><span className="annotations-eyebrow">Annotation explorer</span><h2>Nhãn dữ liệu</h2><p>Chọn một loại để xem nội dung nhãn tương ứng trên từng ảnh.</p></div>
        <div className="annotations-live-actions">
          <label>
            <span>Version</span>
            <select
              className="version-select"
              value={versionContext.kind === "frozen" ? versionContext.dataset_version : "live"}
              onChange={(event) => {
                const value = event.target.value;
                if (value === "live") return;
                onVersionContextChange({ kind: "frozen", dataset_version: value });
              }}
            >
              <option value="live">Live (đang cập nhật)</option>
              {versions.map((version) => (
                <option key={version.dataset_version} value={version.dataset_version}>
                  {version.dataset_version} ({version.member_count.toLocaleString()} ảnh)
                </option>
              ))}
            </select>
          </label>
          <button type="button" className={`btn primary annotation-prelabel-start${prelabelActive ? " active" : ""}`} onClick={handleStartPrelabel} disabled={prelabelStarting || prelabelActive}>
            <Icon name="spark" />
            {prelabelStarting ? "Đang khởi tạo…" : prelabelActive ? "Prelabel đang chạy" : "Chạy Prelabel"}
          </button>
        </div>
      </header>

      {loading && <div className="annotation-sync-status">Đang chuyển dữ liệu annotation…</div>}

      {prelabelError && <div className="annotation-prelabel-error" role="alert"><Icon name="spark" /><div><strong>Không thể cập nhật Prelabel</strong><span>{prelabelError}</span></div></div>}

      {prelabelRun && (
        <div className="annotation-prelabel-status">
          {prelabelActive && (
            <div className="annotation-prelabel-card running">
              <div className="annotation-prelabel-card-header">
                <span className="annotation-prelabel-icon"><Icon name="spark" /></span>
                <div className="annotation-prelabel-copy">
                  <span>Prelabel pipeline</span>
                  <strong>{PRELABEL_STATUS_LABEL[prelabelRun.status]}</strong>
                  <small>Run {prelabelRun.run_id.slice(0, 8)} · bắt đầu {new Date(prelabelRun.created_at).toLocaleString("vi-VN")}</small>
                </div>
                <div className="annotation-prelabel-header-actions">
                  <span className="annotation-prelabel-state"><i />Đang chạy</span>
                  {prelabelRun.status !== "merging" && (
                    <button type="button" className="annotation-prelabel-stop" onClick={handleCancelPrelabel} disabled={prelabelCancelling}>
                      {prelabelCancelling ? "Đang dừng…" : "Dừng tiến trình"}
                    </button>
                  )}
                </div>
              </div>
              <div className="annotation-prelabel-metrics">
                <div><span>Tổng số ảnh</span><strong>{prelabelRun.n_total.toLocaleString()}</strong></div>
                <div><span>Đã xử lý</span><strong>{prelabelRun.n_done.toLocaleString()}</strong></div>
                <div className={prelabelRun.n_failed > 0 ? "has-error" : ""}><span>Ảnh lỗi</span><strong>{prelabelRun.n_failed.toLocaleString()}</strong></div>
                <div><span>Tiến độ</span><strong>{prelabelPct}%</strong></div>
              </div>
              <div className="annotation-prelabel-progress-block">
                <div><span>{prelabelRun.status === "merging" ? "Đang hợp nhất kết quả và đóng băng version" : "Đang gửi ảnh qua model nhận diện"}</span><strong>{prelabelRun.n_done + prelabelRun.n_failed}/{prelabelRun.n_total}</strong></div>
                <div className="annotation-prelabel-progress"><i style={{ width: `${Math.max(prelabelPct, 3)}%` }} /></div>
                <small>Bạn có thể chuyển tab; tiến trình vẫn tiếp tục chạy trên server.</small>
              </div>
            </div>
          )}
          {prelabelRun.status === "done" && (
            <div className="annotation-prelabel-card done">
              <div className="annotation-prelabel-card-header">
                <span className="annotation-prelabel-icon"><Icon name="check" /></span>
                <div className="annotation-prelabel-copy">
                  <span>Prelabel pipeline</span>
                  <strong>Prelabel hoàn tất</strong>
                  <small>Hoàn thành lúc {new Date(prelabelRun.updated_at).toLocaleString("vi-VN")}</small>
                </div>
                <span className="annotation-prelabel-state"><Icon name="check" />Hoàn tất</span>
              </div>
              <div className="annotation-prelabel-complete-body">
                <div><span>Version đã tạo</span><strong>{prelabelRun.dataset_version ?? "Version mới"}</strong><small>{prelabelRun.n_done.toLocaleString()} ảnh thành công{prelabelRun.n_failed > 0 && ` · ${prelabelRun.n_failed} ảnh lỗi`}</small></div>
                {prelabelRun.dataset_version && <button type="button" onClick={() => onVersionContextChange({ kind: "frozen", dataset_version: prelabelRun.dataset_version! })}>Xem annotation version <Icon name="arrow" /></button>}
              </div>
              {prelabelRun.error_msg && <div className="annotation-prelabel-warning">{prelabelRun.error_msg}</div>}
            </div>
          )}
          {prelabelRun.status === "failed" && (
            <div className="annotation-prelabel-card failed">
              <div className="annotation-prelabel-card-header">
                <span className="annotation-prelabel-icon">!</span>
                <div className="annotation-prelabel-copy"><span>Prelabel pipeline</span><strong>Không thể hoàn tất Prelabel</strong><small>Run {prelabelRun.run_id.slice(0, 8)} · {new Date(prelabelRun.updated_at).toLocaleString("vi-VN")}</small></div>
                <span className="annotation-prelabel-state">Thất bại</span>
              </div>
              <div className="annotation-prelabel-failure"><strong>Nguyên nhân</strong><p>{prelabelRun.error_msg || "Server không trả về nguyên nhân cụ thể."}</p><button type="button" className="btn" onClick={handleStartPrelabel} disabled={prelabelStarting}>{prelabelStarting ? "Đang thử lại…" : "Chạy lại Prelabel"}</button></div>
            </div>
          )}
          {prelabelRun.status === "cancelled" && (
            <div className="annotation-prelabel-card cancelled">
              <div className="annotation-prelabel-card-header">
                <span className="annotation-prelabel-icon">■</span>
                <div className="annotation-prelabel-copy"><span>Prelabel pipeline</span><strong>Tiến trình đã dừng</strong><small>Run {prelabelRun.run_id.slice(0, 8)} · dừng lúc {new Date(prelabelRun.updated_at).toLocaleString("vi-VN")}</small></div>
                <span className="annotation-prelabel-state">Đã dừng</span>
              </div>
              <div className="annotation-prelabel-failure"><strong>Kết quả</strong><p>{prelabelRun.n_done.toLocaleString()} ảnh đã hoàn tất trước khi dừng. Không tạo version từ run này.</p><button type="button" className="btn" onClick={handleStartPrelabel} disabled={prelabelStarting}>{prelabelStarting ? "Đang khởi tạo…" : "Chạy Prelabel mới"}</button></div>
            </div>
          )}
        </div>
      )}

      {typeGroups.length === 0 ? <div className="empty-state">Dataset này chưa có annotation.</div> : (
        <div className="annotation-explorer">
          <aside className="annotation-type-sidebar" aria-label="Các loại annotation">
            <div className="annotation-sidebar-title"><span>Loại nhãn</span><span>{typeGroups.length}</span></div>
            <div className="annotation-type-list">
              {typeGroups.map((group) => {
                const active = group.key === selectedType;
                return (
                  <button type="button" className={`annotation-type-button${active ? " active" : ""}`} key={group.key} onClick={() => setSelectedType(group.key)} aria-pressed={active}>
                    <span className="annotation-type-icon"><Icon name="bbox" /></span>
                    <span className="annotation-type-copy"><strong>{group.task}</strong><span>{group.annotationFormat} · {group.sets.length} set</span></span>
                    <Icon name="arrow" />
                  </button>
                );
              })}
            </div>
          </aside>

          <div className="annotation-preview-panel">
            {selectedGroup && <>
              <div className="annotation-preview-header">
                <div><div className="annotation-preview-title"><span>{selectedGroup.task}</span><span className="annotation-format-pill">{selectedGroup.annotationFormat}</span></div></div>
                <div className="annotation-preview-stats"><strong>{preview?.total_rows.toLocaleString() ?? "—"}</strong><span>rows</span></div>
              </div>

              <AnnotationRowsTable preview={preview} loading={previewLoading} error={previewError} />

              <div className="annotation-set-section">
                <div className="annotation-set-section-title"><div><span>Annotation sets</span><strong>{selectedGroup.sets.length} file nguồn</strong></div><span>{selectedGroup.assetCount.toLocaleString()} asset references</span></div>
                <div className="annotation-set-list">
                  {selectedGroup.sets.map((item) => {
                    return (
                      <div className="annotation-set-row" key={item.annotation_set_id}>
                        <span className="annotation-set-file-icon"><Icon name="json" /></span>
                        <div className="annotation-set-file"><strong title={item.original_name}>{item.original_name}</strong><span>{item.created_by} · {new Date(item.created_at).toLocaleString()}</span></div>
                        {isSuperseded(item, items) && <span className="annotation-superseded">superseded</span>}
                      </div>
                    );
                  })}
                </div>
              </div>
            </>}
          </div>
        </div>
      )}
    </section>
  );
}
