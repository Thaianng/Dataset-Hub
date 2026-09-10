import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams, useHistory, useLocation } from "react-router-dom";
import {
  ApiError,
  getDataset,
  getDatasetVersionStats,
  listSources,
} from "../api/client";
import type { DatasetResponse, VersionStatsResponse } from "../api/types";
import {
  DATASET_STATUS_BY_KEY,
  GATED_BY_KEY,
  READINESS_BY_KEY,
  SENSITIVE_VISIBILITY_BY_KEY,
  SYNTHETIC_BADGE,
  labelCoverage,
} from "../vocab";
import { Icon, type IconName } from "../components/hf/icons";
import DataStudioTab from "./tabs/DataStudioTab";
import ViewerTab from "./tabs/ViewerTab";
import LabelingTab from "./tabs/LabelingTab";
import VersionsTab from "./tabs/VersionsTab";
import InfoTab from "./tabs/InfoTab";
import ActivityTab from "./tabs/ActivityTab";
import SourcesTab from "./tabs/SourcesTab";
import WorkforceTab from "./tabs/WorkforceTab";
import DownloadDatasetDialog from "./tabs/DownloadDatasetDialog";
import type { VersionContext } from "./versionContext";
import { SideNav } from "../components/ui/side-nav";

type TabKey =
  | "studio"
  | "viewer"
  | "annotations"
  | "labeling"
  | "versions"
  | "sources"
  | "activity"
  | "members"
  | "info";

interface LoadedVersionStats {
  datasetId: string;
  datasetVersion: string;
  stats: VersionStatsResponse;
}

// Annotation results belong to the labeling workspace, not release management.
const TAB_GROUPS: { title: string; items: { key: TabKey; label: string; icon: IconName; iconColor: string }[] }[] = [
  {
    title: "Dữ liệu",
    items: [
      { key: "viewer", label: "Dữ liệu", icon: "doc", iconColor: "#0e7490" },
      { key: "studio", label: "Data Studio", icon: "table", iconColor: "#0e7490" },
      { key: "sources", label: "Nguồn", icon: "download", iconColor: "#0e7490" },
    ],
  },
  {
    title: "Sử dụng dữ liệu",
    items: [
      { key: "versions", label: "Phiên bản", icon: "stack", iconColor: "#6d28d9" },
    ],
  },
  {
    title: "Quản trị",
    items: [
      { key: "activity", label: "Hoạt động", icon: "clock", iconColor: "#b45309" },
      { key: "members", label: "Nhân sự", icon: "users", iconColor: "#0e7490" },
      { key: "info", label: "Thông tin", icon: "table", iconColor: "#566373" },
    ],
  },
];

const TABS: { key: TabKey; label: string; icon: IconName }[] = TAB_GROUPS.flatMap(
  (group) => group.items,
);

function isTabKey(value: string | null): value is TabKey {
  return value === "labeling" || value === "annotations" || (value !== null && TABS.some((item) => item.key === value));
}

export default function DatasetDetailPage() {
  // Route dùng dataset_id (UUID) chứ không phải slug: đó là khoá mà
  // /v1/assets/search và /v1/annotation-sets/search nhận.
  const { slug: datasetId } = useParams<{ slug: string }>();
  // tab + version đi vào URL query để F5 không mất chế độ đang xem — trước
  // đây tab chỉ là useState nên refresh luôn rơi về "viewer"/Live.
  const history = useHistory();
  const location = useLocation();
  const searchParams = new URLSearchParams(location.search);
  function setSearchParams(update: (previous: URLSearchParams) => URLSearchParams): void {
    history.push({ ...location, search: `?${update(new URLSearchParams(location.search)).toString()}` });
  }
  const tabParam = searchParams.get("tab");
  const tab: TabKey = tabParam === "annotations" ? "viewer" : isTabKey(tabParam) ? tabParam : "viewer";
  const versionParam = searchParams.get("v");
  const versionContext: VersionContext = versionParam
    ? { kind: "frozen", dataset_version: versionParam }
    : { kind: "live" };
  const selectedVersionName = versionContext.kind === "frozen"
    ? versionContext.dataset_version
    : null;

  function openDefaultTab(next: TabKey) {
    setSearchParams((previous) => {
      const params = new URLSearchParams(previous);
      params.set("tab", next);
      if (next !== "viewer" && next !== "annotations" && next !== "studio") {
        params.delete("v");
      }
      return params;
    });
  }

  function openVersionInViewer(datasetVersion: string) {
    setSearchParams((previous) => {
      const params = new URLSearchParams(previous);
      params.set("tab", "viewer");
      params.set("v", datasetVersion);
      return params;
    });
  }

  function setVersionContext(next: VersionContext) {
    setSearchParams((previous) => {
      const params = new URLSearchParams(previous);
      if (next.kind === "live") {
        params.delete("v");
      } else {
        params.set("v", next.dataset_version);
      }
      return params;
    });
  }

  const [dataset, setDataset] = useState<DatasetResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [loadedVersionStats, setLoadedVersionStats] = useState<LoadedVersionStats | null>(null);
  const [versionStatsLoading, setVersionStatsLoading] = useState(false);
  const [versionStatsError, setVersionStatsError] = useState<string | null>(null);
  // Số nguồn đang chờ người duyệt. Đây là thứ DUY NHẤT báo cho người dùng biết
  // có dữ liệu đang nằm im chờ họ: nguồn 'pending' không tự kéo, nên nếu không
  // hiện ở đâu cả thì một bộ vừa dán link xong trông y hệt một bộ rỗng. Cần
  // nhất cho nguồn NHÃN mà pha 2 Hugging Face tự đăng ký sau khi ảnh kéo xong
  // — lúc đó người dùng đã rời wizard từ lâu.
  const [pendingSources, setPendingSources] = useState(0);
  const [pendingSourcesError, setPendingSourcesError] = useState<string | null>(null);
  const pendingSourcesRequestId = useRef(0);

  const refreshDataset = useCallback(() => {
    if (!datasetId) return;
    getDataset(datasetId)
      .then(setDataset)
      .catch((err) => setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err)));
  }, [datasetId]);

  useEffect(() => {
    if (!datasetId) return;
    let cancelled = false;
    setLoading(true);
    getDataset(datasetId)
      .then((response) => {
        if (!cancelled) setDataset(response);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [datasetId]);

  function refreshPendingSources() {
    if (!datasetId) return;
    const requestId = ++pendingSourcesRequestId.current;
    listSources(datasetId)
      .then((rows) => {
        if (requestId !== pendingSourcesRequestId.current) return;
        setPendingSources(rows.filter((row) => row.status === "pending").length);
        setPendingSourcesError(null);
      })
      .catch((err) => {
        if (requestId !== pendingSourcesRequestId.current) return;
        setPendingSourcesError(
          err instanceof ApiError ? `${err.status}: ${err.message}` : String(err),
        );
      });
  }


  useEffect(() => {
    if (!datasetId) return;
    const refresh = () => {
      if (document.visibilityState === "visible") {
        refreshPendingSources();
      }
    };
    refreshPendingSources();
    const timer = window.setInterval(refresh, 30000);
    window.addEventListener("focus", refresh);
    return () => {
      pendingSourcesRequestId.current += 1;
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId]);

  useEffect(() => {
    if (!datasetId || selectedVersionName === null) {
      setVersionStatsLoading(false);
      setVersionStatsError(null);
      return;
    }
    let cancelled = false;
    setVersionStatsLoading(true);
    setVersionStatsError(null);
    getDatasetVersionStats(datasetId, selectedVersionName)
      .then((response) => {
        if (!cancelled) {
          setLoadedVersionStats({
            datasetId,
            datasetVersion: selectedVersionName,
            stats: response,
          });
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setVersionStatsError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
        }
      })
      .finally(() => {
        if (!cancelled) setVersionStatsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [datasetId, selectedVersionName]);

  useEffect(() => {
    if (!datasetId) return;
    const refresh = () => {
      if (document.visibilityState === "visible") refreshDataset();
    };
    const timer = window.setInterval(refresh, 30000);
    window.addEventListener("focus", refresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [datasetId, refreshDataset]);

  if (loading) {
    return (
      <div className="detail-loading">
        <i />
        <span>Đang tải dataset…</span>
      </div>
    );
  }

  if (!dataset) {
    return (
      <div className="detail-failure">
        <div className="error-banner">
          Không tải được dataset "{datasetId}": {error ?? "không tồn tại"}
        </div>
        <Link to="/datasets" className="btn">
          ← Về danh sách dataset
        </Link>
      </div>
    );
  }

  const readiness = READINESS_BY_KEY.get(dataset.readiness);
  const sensitivity = SENSITIVE_VISIBILITY_BY_KEY.get(dataset.visibility);
  const isSnapshot = versionContext.kind === "frozen";
  const matchingVersionStats = isSnapshot
    && loadedVersionStats?.datasetId === dataset.dataset_id
    && loadedVersionStats.datasetVersion === versionContext.dataset_version
    ? loadedVersionStats.stats
    : null;
  const displayedAssets = isSnapshot
    ? matchingVersionStats?.member_count ?? null
    : dataset.n_assets;
  const displayedLabeled = isSnapshot
    ? matchingVersionStats?.labeled_member_count ?? null
    : dataset.n_labeled_assets;
  const displayedUnlabeled = isSnapshot
    ? matchingVersionStats?.unlabeled_member_count ?? null
    : dataset.n_unlabeled_assets;
  const displayedAnnotationSets = isSnapshot
    ? matchingVersionStats?.annotation_set_count ?? null
    : dataset.n_annotation_sets;
  const coverage = displayedAssets !== null && displayedLabeled !== null
    ? labelCoverage(displayedLabeled, displayedAssets)
    : null;
  const slugParts = dataset.slug.split("/");
  const repositoryName = slugParts[slugParts.length - 1];

  return (
    <div className="detail-shell">
      <header className="detail-header">
        <div className="detail-header-inner">
          {/* Ba tầng dọc (dòng repo → mô tả → hàng facet) chiếm 196px trước
              khi tới nội dung — 22% khung nhìn cho phần đầu trang. Gộp còn
              hai: tên + trạng thái trên một hàng, facet kỹ thuật nối vào
              dòng mô tả. */}
          <div className="detail-repository-line">
            <Icon name="stack" />
            <h1>
              <span>Datasets:</span>
              <strong>{dataset.owner}</strong>
              <i>/</i>
              {repositoryName}
            </h1>
            <div className="detail-header-state">
              {readiness && (
                <span className="detail-facet" style={{ color: readiness.color }}>
                  {readiness.label}
                </span>
              )}
              <span className="detail-facet">
                {DATASET_STATUS_BY_KEY.get(dataset.status)?.label ?? dataset.status}
              </span>
              <span className="detail-facet">{dataset.visibility}</span>
              {sensitivity && (
                <span
                  className="detail-facet"
                  title={sensitivity.hint}
                  style={{ color: sensitivity.color }}
                >
                  <Icon name={sensitivity.icon} color={sensitivity.color} />
                  {sensitivity.label}
                </span>
              )}
              {dataset.is_synthetic && (
                <span
                  className="detail-facet"
                  title={SYNTHETIC_BADGE.hint}
                  style={{ color: SYNTHETIC_BADGE.color }}
                >
                  <Icon name={SYNTHETIC_BADGE.icon} color={SYNTHETIC_BADGE.color} />
                  {SYNTHETIC_BADGE.label}
                </span>
              )}
            </div>
          </div>

          <div className="detail-meta-line">
          <p className="detail-summary">
            <strong>{dataset.pretty_name}</strong>
            <span>·</span>
            {dataset.description || "Dataset chưa có mô tả."}
          </p>

          <div className="detail-facets" aria-label="Dataset metadata">
            {dataset.task_categories.length > 0 && (
              <div className="detail-facet-group">
                <span>Tasks:</span>
                {dataset.task_categories.map((task) => (
                  <span className="detail-facet" key={task}><Icon name="bbox" />{task}</span>
                ))}
              </div>
            )}
            {dataset.modalities.length > 0 && (
              <div className="detail-facet-group">
                <span>Modalities:</span>
                {dataset.modalities.map((modality) => (
                  <span className="detail-facet" key={modality}><Icon name="image" />{modality}</span>
                ))}
              </div>
            )}
            {dataset.languages.length > 0 && (
              <div className="detail-facet-group">
                <span>Languages:</span>
                {dataset.languages.map((language) => (
                  <span className="detail-facet" key={language}><Icon name="globe" />{language}</span>
                ))}
              </div>
            )}
            <div className="detail-facet-group">
              <span>Size:</span>
              <span className="detail-facet">{dataset.size_bucket}</span>
            </div>
            {dataset.license && (
              <div className="detail-facet-group">
                <span>License:</span>
                <span className="detail-facet"><Icon name="doc" />{dataset.license}</span>
              </div>
            )}
          </div>
          </div>

        </div>
      </header>

      <div className={`detail-body${tab === "studio" ? " hub-studio-body" : tab === "members" ? " hub-workforce-body" : ""}`}>
        <aside className="detail-sidenav">
          <SideNav
            groups={TAB_GROUPS.map((group) => ({
              title: group.title,
              items: group.items.map((item) => ({
                key: item.key,
                label: item.label,
                icon: <Icon name={item.icon} color={item.iconColor} />,
                badge:
                  item.key === "sources"
                    ? pendingSourcesError !== null
                      ? "!"
                      : pendingSources
                    : null,
                badgeTitle:
                  item.key === "sources"
                    ? (pendingSourcesError ??
                      `${pendingSources} nguồn đang chờ bạn duyệt file`)
                    : undefined,
              })),
            }))}
            active={tab === "labeling" ? "viewer" : tab}
            onSelect={(key) => openDefaultTab(key as TabKey)}
            className="dataset-detail-side-nav"
          />
        </aside>
        <main className={`detail-content-panel${tab !== "labeling" && tab !== "annotations" ? " hub-detail-content" : ""}`} data-testid={`dataset-content-${tab}`}>
          {(tab === "viewer" || tab === "labeling") && <div className="hub-data-navigation" role="group" aria-label="Không gian dữ liệu">
            <button type="button" data-testid="dataset-data-files" aria-pressed={tab === "viewer"} onClick={() => openDefaultTab("viewer")}>Tệp dữ liệu</button>
            <button type="button" data-testid="dataset-data-assignment" aria-pressed={tab === "labeling"} onClick={() => openDefaultTab("labeling")}>Phân công</button>
          </div>}
          {tab === "viewer" && (
            <ViewerTab
              datasetId={dataset.dataset_id}
              totalRows={dataset.n_assets}
              onUpdated={refreshDataset}
              onAssignment={() => openDefaultTab("labeling")}
              versionContext={versionContext}
              onVersionContextChange={setVersionContext}
            />
          )}
          {tab === "studio" && <DataStudioTab datasetId={dataset.dataset_id} versionContext={versionContext}
            onVersionContextChange={setVersionContext} onUpdated={refreshDataset} onAssignment={() => openDefaultTab("labeling")} />}
          {tab === "labeling" && <LabelingTab dataset={dataset} />}
          {tab === "versions" && (
            <VersionsTab
              dataset={dataset}
              datasetId={dataset.dataset_id}
              datasetName={dataset.slug}
              onVersionFrozen={refreshDataset}
              onOpenInViewer={openVersionInViewer}
              onOpenWorking={() => { setVersionContext({ kind: "live" }); openDefaultTab("viewer"); }}
            />
          )}
          {tab === "sources" && (
            <SourcesTab
              datasetId={dataset.dataset_id}
              onPendingChange={(count) => {
                setPendingSources(count);
                setPendingSourcesError(null);
              }}
            />
          )}
          {tab === "activity" && <ActivityTab datasetId={dataset.dataset_id} />}
          {tab === "members" && <WorkforceTab datasetId={dataset.dataset_id} />}
          {tab === "info" && <InfoTab dataset={dataset} onUpdated={setDataset} />}
        </main>

        {tab !== "studio" && tab !== "members" && <aside className={`panel side-panel${versionStatsLoading ? " syncing" : ""}`} aria-busy={versionStatsLoading}>
          <div className="side-panel-heading">
            <h2>{dataset.pretty_name}</h2>
          </div>
          <button
            type="button"
            className="side-download-btn"
            onClick={() => setDownloading(true)}
          >
            <span className="side-download-icon"><Icon name="download" /></span>
            <span className="side-download-copy">
              <strong>Tải dataset</strong>
              <small>Ảnh và nhãn nguyên bản</small>
            </span>
            <span className="side-download-arrow" aria-hidden="true">→</span>
          </button>
          <div className="side-coverage">
            <div>
              <span>Độ phủ nhãn</span>
              <strong>{coverage === null ? "—" : `${coverage}%`}</strong>
            </div>
            <div className="side-progress">
              <i
                style={{
                  width: `${coverage ?? 0}%`,
                  background: readiness?.color ?? "var(--color-primary)",
                }}
              />
            </div>
          </div>
          <div className="side-stat-grid">
            <div className="side-stat">
              <span>Ảnh</span>
              <strong>{displayedAssets?.toLocaleString() ?? "—"}</strong>
            </div>
            <div className="side-stat">
              <span>Đã có nhãn</span>
              <strong>{displayedLabeled?.toLocaleString() ?? "—"}</strong>
            </div>
            {displayedUnlabeled !== null && displayedUnlabeled > 0 ? (
              <button
                type="button"
                className="side-stat side-stat-action"
                onClick={() => openDefaultTab("labeling")}
                title="Mở tab Gán nhãn"
              >
                <span>Chưa có nhãn</span>
                <strong>{displayedUnlabeled.toLocaleString()}</strong>
              </button>
            ) : (
              <div className="side-stat">
                <span>Chưa có nhãn</span>
                <strong>{displayedUnlabeled?.toLocaleString() ?? "—"}</strong>
              </div>
            )}
            <div className="side-stat">
              <span>Bộ nhãn</span>
              <strong>{displayedAnnotationSets ?? "—"}</strong>
            </div>
            <div className="side-stat">
              <span>Version đã đóng</span>
              <strong>{dataset.n_frozen_versions}</strong>
            </div>
          </div>
          <dl className="side-facts">
            <div>
              <dt>Kiểm soát truy cập</dt>
              <dd title={GATED_BY_KEY.get(dataset.gated)?.hint}>
                {GATED_BY_KEY.get(dataset.gated)?.label ?? dataset.gated}
              </dd>
            </div>
            <div>
              <dt>Cập nhật</dt>
              <dd>
                <time dateTime={dataset.updated_at}>
                  {new Date(dataset.updated_at).toLocaleDateString("vi-VN")}
                </time>
              </dd>
            </div>
          </dl>
        </aside>}
      </div>

      {downloading && (
        <DownloadDatasetDialog
          dataset={dataset}
          initialVersionContext={versionContext}
          onClose={() => setDownloading(false)}
        />
      )}
    </div>
  );
}
