import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import {
  useEffect, useMemo, useRef, useState,
} from "react";
import {
  ApiError,
  getVersionManifest,
  listDatasetVersions,
  reviewAnnotationSet,
  searchAnnotationRows,
  searchAnnotationSets,
  searchVersionAnnotationRows,
} from "../../api/client";
import type {
  AnnotationRowsResponse,
  AnnotationSetResponse,
  AnnotationSetSnapshotEntry,
  JsonValue,
  VersionResponse,
} from "../../api/types";
import { useAuthenticatedThumbnail } from "../../api/useAuthenticatedThumbnail";
import { Icon } from "../../components/hf/icons";
import type { VersionContext } from "../versionContext";
import { ListSkeleton } from "../../components/ui/skeleton";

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

const EMPTY_ANNOTATION_SETS: AnnotationSetResponse[] = [];
const EMPTY_SNAPSHOT: Record<string, AnnotationSetSnapshotEntry> = {};

interface AnnotationViewData {
  context: VersionContext;
  items: AnnotationSetResponse[];
  snapshot: Record<string, AnnotationSetSnapshotEntry>;
  splitCounts: Record<string, number>;
}

const VERSION_SPLITS: Array<{ key: SplitName; label: string }> = [
  { key: "train", label: translate("Train") },
  { key: "val", label: translate("Val") },
  { key: "test", label: translate("Test") },
];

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
      if (item.review_status === "accepted") {
        existing.assetCount += item.asset_reference_count;
      }
      return;
    }
    grouped.set(key, {
      key,
      task: item.task,
      annotationFormat: item.annotation_format,
      sets: [item],
      assetCount: item.review_status === "accepted" ? item.asset_reference_count : 0,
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
    const previousSortKey = previous === undefined ?
      null :
      `${previous[1].created_at ?? ""}:${previous[0]}`;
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

function AnnotationThumbnail({ hash, name }: { hash: string | null; name: string }): React.JSX.Element {
  const container = useRef<HTMLSpanElement>(null);
  const [visible, setVisible] = useState(false);
  const thumbnail = useAuthenticatedThumbnail(visible ? hash : null);

  useEffect(() => {
    const element = container.current;
    if (!element) return undefined;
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
      {thumbnail.src !== null ?
        <img src={thumbnail.src} alt={name} decoding="async" /> :
        thumbnail.error === null ?
          <Icon name="image" /> :
          <span className="annotation-thumbnail-error">{translate("ERR")}</span>}
    </span>
  );
}

function isJsonObject(value: JsonValue): value is { [key: string]: JsonValue } {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function summarizeLabel(label: JsonValue): { count: number | null; categories: string[] } {
  if (!isJsonObject(label)) return { count: null, categories: [] };
  const records = Array.isArray(label.annotations) ?
    label.annotations :
    Array.isArray(label.objects) ?
      label.objects :
      null;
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
}): React.JSX.Element {
  if (loading && preview === null) return <div className="annotation-loading">{translate("Đang đọc nội dung nhãn...")}</div>;
  if (error) return <div className="error-banner">{`${translate("Không thể tạo preview:")} `}{error}</div>;
  if (!preview || preview.rows.length === 0) {
    return <div className="annotation-loading">{translate("Split này không có record nhãn phù hợp.")}</div>;
  }
  return (
    <>
      {loading && <div className="annotation-row-refresh">{translate("Đang cập nhật nội dung nhãn…")}</div>}
      <div className="annotation-table-wrap">
        <table className="annotation-rows-table">
          <thead><tr><th>#</th><th>{translate("Ảnh / record")}</th><th>{translate("Nội dung nhãn")}</th></tr></thead>
          <tbody>
            {preview.rows.map((row, index) => {
              const reference = row.asset_reference ?? row.original_name;
              const summary = summarizeLabel(row.label);
              return (
                <tr key={`${row.annotation_set_id}:${row.content_sha256 ?? reference}:${index}`}>
                  <td className="annotation-row-number">{index}</td>
                  <td><div className="annotation-asset-cell"><AnnotationThumbnail hash={row.content_sha256} name={reference} /><div><strong title={reference}>{reference}</strong><span>{row.content_sha256 ? `${row.content_sha256.slice(0, 10)}…` : translate("Chưa khớp ảnh")}</span></div></div></td>
                  <td>
                    <div className="annotation-label-cell">
                      <div className="annotation-label-summary">
                        <strong>{summary.count === null ? translate("Nhãn JSON") : formatMessage("{0} đối tượng", [String(summary.count)])}</strong>
                        {summary.categories.map((category) => <span key={category}>{category}</span>)}
                      </div>
                      <details className="annotation-json-details">
                        <summary><span><Icon name="json" />{` ${translate("Xem nội dung JSON")}`}</span><small title={row.original_name}>{row.original_name}</small></summary>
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
      {preview.truncated && <div className="annotation-truncated-note">{translate("Đang hiển thị 100 row đầu tiên của split này.")}</div>}
    </>
  );
}

export default function AnnotationsTab({
  datasetId,
  versionContext,
  onVersionContextChange,
  onPendingChange,
}: {
  datasetId: string;
  versionContext: VersionContext;
  onVersionContextChange: (next: VersionContext) => void;
  onPendingChange?: (count: number) => void;
}): React.JSX.Element {
  const [viewData, setViewData] = useState<AnnotationViewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedType, setSelectedType] = useState<string | null>(null);
  const [preview, setPreview] = useState<AnnotationRowsResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [frozenSplit, setFrozenSplit] = useState<SplitName | null>(null);
  const [versions, setVersions] = useState<VersionResponse[] | null>(null);
  const [versionsError, setVersionsError] = useState<string | null>(null);
  const [reviewingId, setReviewingId] = useState<string | null>(null);
  const loadRequestId = useRef(0);

  const isLive = versionContext.kind === "live";
  const displayedContext = viewData?.context ?? versionContext;
  const displayedIsLive = displayedContext.kind === "live";
  const items = viewData?.items ?? EMPTY_ANNOTATION_SETS;
  const snapshot = viewData?.snapshot ?? EMPTY_SNAPSHOT;
  const splitCounts = viewData?.splitCounts ?? {};
  const typeGroups = useMemo(() => groupAnnotationSets(items), [items]);
  const snapshotGroups = useMemo(() => groupSnapshot(snapshot), [snapshot]);
  const selectedGroup = typeGroups.find((group) => group.key === selectedType) ?? null;
  const selectedSnapshotGroup = snapshotGroups.find((group) => group.key === selectedType) ?? null;
  const selectedPreviewTask = displayedIsLive ?
    selectedGroup?.task ?? null :
    selectedSnapshotGroup?.task ?? null;
  const selectedPreviewFormat = displayedIsLive ?
    selectedGroup?.annotationFormat ?? null :
    selectedSnapshotGroup?.annotationFormat ?? null;
  const selectedPreviewRevision = displayedIsLive ?
    selectedGroup?.sets.map((item) => item.annotation_set_id).sort().join(":") ?? "" :
    selectedSnapshotGroup?.entries.map(([annotationSetId]) => annotationSetId).sort().join(":") ?? "";
  const displayedDatasetVersion = displayedContext.kind === "frozen" ?
    displayedContext.dataset_version :
    null;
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

  function load(): void {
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

  async function reviewSet(
    annotationSetId: string,
    decision: "accepted" | "rejected",
  ): Promise<void> {
    setReviewingId(annotationSetId);
    setError(null);
    try {
      const updated = await reviewAnnotationSet(annotationSetId, decision);
      setViewData((current) => {
        if (current === null || current.context.kind !== "live") return current;
        const nextItems = current.items.map((item) => (item.annotation_set_id === annotationSetId ? updated : item),
        );
        onPendingChange?.(
          nextItems.filter((item) => item.review_status === "pending").length,
        );
        return {
          ...current,
          items: nextItems,
        };
      });
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setReviewingId(null);
    }
  }

  useEffect(() => {
    if (versions === null || versionsError) return undefined;
    load();
    return () => {
      loadRequestId.current += 1;
    };
  }, [datasetId, versions, versionsError, versionContext.kind, versionContext.kind === "frozen" ? versionContext.dataset_version : null]);

  useEffect(() => {
    if (!isLive || versions === null) return undefined;
    let cancelled = false;
    const refresh = (): void => {
      if (document.visibilityState !== "visible") return;
      searchAnnotationSets({ dataset_id: datasetId, limit: 500, active_only: true })
        .then((annotationResponse) => {
          if (cancelled) return;
          setViewData((current) => {
            if (current?.context.kind !== "live") return current;
            if (annotationSetRevision(current.items) === annotationSetRevision(annotationResponse.items)) {
              return current;
            }
            return { ...current, items: annotationResponse.items };
          });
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
    if (selectedPreviewTask === null || selectedPreviewFormat === null) return undefined;
    if (!displayedIsLive && displayedDatasetVersion === null) return undefined;
    let cancelled = false;
    setPreviewLoading(true);
    setPreviewError(null);
    const request = displayedDatasetVersion === null ?
      searchAnnotationRows({
        dataset_id: datasetId, task: selectedPreviewTask, annotation_format: selectedPreviewFormat, limit: 100,
      }) :
      searchVersionAnnotationRows(datasetId, displayedDatasetVersion, {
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

  if (versions === null || (loading && viewData === null)) return <ListSkeleton rows={4} height={64} label={translate("Đang tải dữ liệu nhãn")} />;
  if (versionsError) return <div className="error-banner">{`${translate("Không thể tải danh sách version:")} `}{versionsError}</div>;
  if (error) return <div className="error-banner">{`${translate("Không thể tải")} `}{isLive ? translate("annotation") : translate("snapshot annotation")}: {error}</div>;

  if (!displayedIsLive) {
    return (
      <section className={`annotations-panel${loading ? " syncing" : ""}`} aria-busy={loading}>
        <header className="annotations-header">
          <div><span className="annotations-eyebrow">{translate("Version annotations")}</span><h2>{`${translate("Nhãn dữ liệu ·")} `}{displayedContext.kind === "frozen" ? displayedContext.dataset_version : translate("Live")}</h2><p>{translate("Chọn split và loại nhãn để xem từng record.")}</p></div>
          <div className="annotation-version-controls">
            <label>
              <span>{translate("Version")}</span>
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
                <option value="live">{translate("Live (đang cập nhật)")}</option>
                {versions.map((version) => (
                  <option key={version.dataset_version} value={version.dataset_version}>
                    {version.dataset_version} ({version.member_count.toLocaleString(intlLocale)}{` ${translate("ảnh)")}`}</option>
                ))}
              </select>
            </label>
            {hasConfiguredSplits ? (
              <div className="annotation-split-picker dataset-split-picker" role="group" aria-label={translate("Chọn split annotation")}>
                {VERSION_SPLITS.map((split) => {
                  const count = splitCounts[split.key] ?? 0;
                  return (
                    <button type="button" key={split.key} className={frozenSplit === split.key ? "active" : ""} onClick={() => setFrozenSplit(split.key)} disabled={count === 0} aria-pressed={frozenSplit === split.key}>
                      <span>{split.label}</span><small>{count.toLocaleString(intlLocale)}</small>
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="annotation-all-split">
                <span>{translate("Split")}</span><strong>{translate("All")}</strong><small>{selectedVersion?.member_count.toLocaleString() ?? "0"}{` ${translate("ảnh")}`}</small>
              </div>
            )}
          </div>
        </header>
        {loading && <div className="annotation-sync-status">{translate("Đang chuyển dữ liệu annotation…")}</div>}
        {snapshotGroups.length === 0 ? (
          <div className="annotation-version-empty">
            <span><Icon name="bbox" /></span>
            <strong>{translate("Version này chưa có nhãn")}</strong>
            <p>{translate("Chọn Live hoặc một version khác ở phía trên để tiếp tục xem annotation.")}</p>
          </div>
        ) : (
          <div className="annotation-explorer">
            <aside className="annotation-type-sidebar" aria-label={translate("Các loại annotation trong version")}>
              <div className="annotation-sidebar-title"><span>{translate("Loại nhãn")}</span><span>{snapshotGroups.length}</span></div>
              <div className="annotation-type-list">
                {snapshotGroups.map((group) => (
                  <button type="button" className={`annotation-type-button${selectedType === group.key ? " active" : ""}`} key={group.key} onClick={() => setSelectedType(group.key)} aria-pressed={selectedType === group.key}>
                    <span className="annotation-type-icon"><Icon name="bbox" /></span>
                    <span className="annotation-type-copy"><strong>{group.task}</strong><span>{group.annotationFormat} · {group.entries.length}{` ${translate("set")}`}</span></span>
                    <Icon name="arrow" />
                  </button>
                ))}
              </div>
            </aside>
            <div className="annotation-preview-panel">
              {selectedSnapshotGroup && <>
                <div className="annotation-preview-header">
                  <div><div className="annotation-preview-title"><span>{selectedSnapshotGroup.task}</span><span className="annotation-format-pill">{selectedSnapshotGroup.annotationFormat}</span></div><p>{`${translate("Nội dung nhãn thuộc split")} `}{frozenSplit ?? translate("all")}{` ${translate("của version")} `}{displayedContext.kind === "frozen" ? displayedContext.dataset_version : translate("Live")}.</p></div>
                  <div className="annotation-preview-stats"><strong>{preview?.total_rows.toLocaleString() ?? "—"}</strong><span>{translate("rows")}</span></div>
                </div>
                <AnnotationRowsTable preview={preview} loading={previewLoading} error={previewError} />
              </>}
            </div>
          </div>
        )}
      </section>
    );
  }

  return (
    <section className={`annotations-panel${loading ? " syncing" : ""}`} aria-busy={loading}>
      <header className="annotations-header">
        <div><span className="annotations-eyebrow">{translate("Annotation explorer")}</span><h2>{translate("Nhãn dữ liệu")}</h2><p>{translate("Chọn một loại để xem nội dung nhãn tương ứng trên từng ảnh.")}</p></div>
        <div className="annotations-live-actions">
          <label>
            <span>{translate("Version")}</span>
            <select
              className="version-select"
              value={versionContext.kind === "frozen" ? versionContext.dataset_version : "live"}
              onChange={(event) => {
                const { value } = event.target;
                if (value === "live") return;
                onVersionContextChange({ kind: "frozen", dataset_version: value });
              }}
            >
              <option value="live">{translate("Live (đang cập nhật)")}</option>
              {versions.map((version) => (
                <option key={version.dataset_version} value={version.dataset_version}>
                  {version.dataset_version} ({version.member_count.toLocaleString(intlLocale)}{` ${translate("ảnh)")}`}</option>
              ))}
            </select>
          </label>
        </div>
      </header>

      {loading && <div className="annotation-sync-status">{translate("Đang chuyển dữ liệu annotation…")}</div>}

      {items.some((item) => item.review_status === "pending") && (
        <div className="note warn" data-testid="pending-annotation-review">
          <b>{translate("Có nhãn đang chờ duyệt")}</b>
          <p>{translate("Với nhãn CVAT, duyệt job bằng Acceptance → Completed trong CVAT. Với nhãn tải lên, chọn Sử dụng hoặc Bỏ qua bên dưới. Nhãn chờ duyệt không được tính vào độ phủ và không đi vào version dataset.")}</p>
        </div>
      )}

      {typeGroups.length === 0 ? <div className="empty-state">{translate("Dataset này chưa có annotation.")}</div> : (
        <div className="annotation-explorer">
          <aside className="annotation-type-sidebar" aria-label={translate("Các loại annotation")}>
            <div className="annotation-sidebar-title"><span>{translate("Loại nhãn")}</span><span>{typeGroups.length}</span></div>
            <div className="annotation-type-list">
              {typeGroups.map((group) => {
                const active = group.key === selectedType;
                return (
                  <button type="button" className={`annotation-type-button${active ? " active" : ""}`} key={group.key} onClick={() => setSelectedType(group.key)} aria-pressed={active}>
                    <span className="annotation-type-icon"><Icon name="bbox" /></span>
                    <span className="annotation-type-copy"><strong>{group.task}</strong><span>{group.annotationFormat} · {group.sets.length}{` ${translate("set")}`}</span></span>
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
                <div className="annotation-preview-stats"><strong>{preview?.total_rows.toLocaleString() ?? "—"}</strong><span>{translate("rows")}</span></div>
              </div>

              <AnnotationRowsTable preview={preview} loading={previewLoading} error={previewError} />

              <div className="annotation-set-section">
                <div className="annotation-set-section-title"><div><span>{translate("Bộ nhãn")}</span><strong>{selectedGroup.sets.length}{` ${translate("file nguồn")}`}</strong></div><span>{selectedGroup.assetCount.toLocaleString(intlLocale)}{` ${translate("tham chiếu ảnh")}`}</span></div>
                <div className="annotation-set-list">
                  {selectedGroup.sets.map((item) => (
                    <div className="annotation-set-row" key={item.annotation_set_id}>
                      <span className="annotation-set-file-icon"><Icon name="json" /></span>
                      <div className="annotation-set-file"><strong title={item.original_name}>{item.original_name}</strong><span>{item.created_by} · {new Date(item.created_at).toLocaleString(intlLocale)}</span></div>
                      {isSuperseded(item, items) && <span className="annotation-superseded">{translate("superseded")}</span>}
                      {!isSuperseded(item, items) && (
                        <div className="annotation-review-actions" data-testid={`annotation-review-${item.annotation_set_id}`}>
                          <span className={`annotation-review-status ${item.review_status}`}>
                            {item.review_status === "pending" ?
                              "Chờ duyệt" :
                              item.review_status === "accepted" ?
                                translate("Đang sử dụng") :
                                translate("Đã bỏ qua")}
                          </span>
                          {item.source_system === "cvat" ? <span>{translate("Duyệt trong job CVAT")}</span> : <><button
                            type="button"
                            className="btn"
                            disabled={reviewingId === item.annotation_set_id || item.review_status === "accepted"}
                            onClick={() => { void reviewSet(item.annotation_set_id, "accepted"); }}
                          >{translate("Sử dụng")}</button>
                          <button
                            type="button"
                            className="btn"
                            disabled={reviewingId === item.annotation_set_id || item.review_status === "rejected"}
                            onClick={() => { void reviewSet(item.annotation_set_id, "rejected"); }}
                          >{translate("Bỏ qua")}</button>
                          </>}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </>}
          </div>
        </div>
      )}
    </section>
  );
}
