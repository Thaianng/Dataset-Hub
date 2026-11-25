import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useCallback, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Link, useParams, useHistory, useLocation,
} from "react-router-dom";
import { useCurrentUser } from "../api/useCurrentUser";
import { useDatasetSources } from "../api/useDatasetQueries";
import {
  getDataset,
  getDatasetVersionStats,
} from "../api/client";
import type { DatasetResponse } from "../api/types";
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
import VersionsTab from "./tabs/VersionsTab";
import InfoTab from "./tabs/InfoTab";
import ActivityTab from "./tabs/ActivityTab";
import SourcesTab from "./tabs/SourcesTab";
import WorkforceTab from "./tabs/WorkforceTab";
import SyntheticTab from "./tabs/SyntheticTab";
import { syntheticSummary } from "./workspace/synthetic";
import DownloadDatasetDialog from "./tabs/DownloadDatasetDialog";
import type { VersionContext } from "./versionContext";
import { SideNav } from "../components/ui/side-nav";

type TabKey =
  | "studio"
  | "viewer"
  | "synthetic"
  | "annotations"
  | "labeling"
  | "versions"
  | "sources"
  | "activity"
  | "members"
  | "info";

// Annotation results belong to the labeling workspace, not release management.
const TAB_GROUPS: { title: string; items: { key: TabKey; label: string; icon: IconName; iconColor: string }[] }[] = [
  {
    title: translate("Dữ liệu"),
    items: [
      {
        key: "viewer", label: translate("Dữ liệu"), icon: "doc", iconColor: "#0e7490",
      },
      // Chỉ hiện khi dataset có metadata.synthetic (nạp bằng push_synthetic).
      {
        key: "synthetic", label: translate("Synthetic"), icon: "spark", iconColor: "#6d28d9",
      },
      {
        key: "studio", label: translate("Data Studio"), icon: "table", iconColor: "#0e7490",
      },
      {
        key: "sources", label: translate("Nguồn"), icon: "download", iconColor: "#0e7490",
      },
    ],
  },
  {
    title: translate("Sử dụng dữ liệu"),
    items: [
      {
        key: "versions", label: translate("Phiên bản"), icon: "stack", iconColor: "#6d28d9",
      },
    ],
  },
  {
    title: translate("Quản trị"),
    items: [
      {
        key: "activity", label: translate("Hoạt động"), icon: "clock", iconColor: "#b45309",
      },
      {
        key: "members", label: translate("Nhân sự"), icon: "users", iconColor: "#0e7490",
      },
      {
        key: "info", label: translate("Thông tin"), icon: "table", iconColor: "#566373",
      },
    ],
  },
];

const TABS: { key: TabKey; label: string; icon: IconName }[] = TAB_GROUPS.flatMap(
  (group) => group.items,
);

function isTabKey(value: string | null): value is TabKey {
  return value === "labeling" || value === "annotations" || (value !== null && TABS.some((item) => item.key === value));
}

export default function DatasetDetailPage(): React.JSX.Element {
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
  const tab: TabKey = tabParam === "labeling" ? "members" : tabParam === "annotations" ? "viewer" : isTabKey(tabParam) ? tabParam : "viewer";
  const versionParam = searchParams.get("v");
  const prelabelRunId = searchParams.get("prelabel");
  const versionContext: VersionContext = versionParam ?
    { kind: "frozen", dataset_version: versionParam } :
    { kind: "live" };
  const selectedVersionName = versionContext.kind === "frozen" ?
    versionContext.dataset_version :
    null;

  function openDefaultTab(next: TabKey): void {
    setSearchParams((previous) => {
      const params = new URLSearchParams(previous);
      params.set("tab", next === "labeling" ? "members" : next);
      params.delete("personnel");
      params.delete("form");
      if (next !== "viewer") params.delete("prelabel");
      if (next === "labeling") params.set("personnel", "tasks");
      if (next !== "viewer" && next !== "annotations" && next !== "studio") {
        params.delete("v");
      }
      return params;
    });
  }

  function openVersionInViewer(datasetVersion: string): void {
    setSearchParams((previous) => {
      const params = new URLSearchParams(previous);
      params.set("tab", "viewer");
      params.set("v", datasetVersion);
      params.delete("prelabel");
      return params;
    });
  }

  function openFormInViewer(form: string): void {
    setSearchParams((previous) => {
      const params = new URLSearchParams(previous);
      params.set("tab", "viewer");
      params.set("form", form);
      params.delete("v");
      params.delete("prelabel");
      return params;
    });
  }

  function setVersionContext(next: VersionContext): void {
    setSearchParams((previous) => {
      const params = new URLSearchParams(previous);
      params.delete("prelabel");
      if (next.kind === "live") {
        params.delete("v");
      } else {
        params.set("v", next.dataset_version);
      }
      return params;
    });
  }

  function setPrelabelRun(runId: string): void {
    setSearchParams((previous) => {
      const params = new URLSearchParams(previous);
      params.delete("v");
      params.set("prelabel", runId);
      return params;
    });
  }

  const queryClient = useQueryClient();
  const userId = useCurrentUser()?.user_id;
  const datasetQuery = useQuery({
    queryKey: ["dataset", userId, datasetId],
    queryFn: ({ signal }) => getDataset(datasetId, signal),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    refetchOnMount: "always",
  });
  const dataset = datasetQuery.isError ? undefined : datasetQuery.data;
  const error = datasetQuery.error?.message;
  const loading = datasetQuery.isPending;
  const [downloading, setDownloading] = useState(false);
  const versionStatsQuery = useQuery({
    queryKey: ["dataset", userId, datasetId, "version-stats", selectedVersionName],
    enabled: selectedVersionName !== null,
    queryFn: ({ signal }) => {
      if (selectedVersionName === null) throw new Error(translate("A version is required to load version statistics"));
      return getDatasetVersionStats(datasetId, selectedVersionName, signal);
    },
  });
  const versionStatsLoading = versionStatsQuery.isFetching;
  // Số nguồn đang chờ người duyệt. Đây là thứ DUY NHẤT báo cho người dùng biết
  // có dữ liệu đang nằm im chờ họ: nguồn 'pending' không tự kéo, nên nếu không
  // hiện ở đâu cả thì một bộ vừa dán link xong trông y hệt một bộ rỗng. Cần
  // nhất cho nguồn NHÃN mà pha 2 Hugging Face tự đăng ký sau khi ảnh kéo xong
  // — lúc đó người dùng đã rời wizard từ lâu.
  const sourcesQuery = useDatasetSources(datasetId);
  const pendingSources = sourcesQuery.data?.filter((source) => source.status === "pending").length ?? 0;
  const pendingSourcesError = sourcesQuery.error?.message ?? null;

  const refreshDataset = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["dataset", userId, datasetId] });
  }, [datasetId, userId, queryClient]);

  function setDataset(updated: DatasetResponse): void {
    queryClient.setQueryData(["dataset", userId, updated.dataset_id], updated);
    void queryClient.invalidateQueries({ queryKey: ["hub", userId, "catalog"] });
  }

  if (loading) {
    return (
      <div className="detail-loading">
        <i />
        <span>{translate("Đang tải dataset…")}</span>
      </div>
    );
  }

  if (!dataset) {
    return (
      <div className="detail-failure">
        <div className="error-banner">{translate("Không tải được dataset \"")}{datasetId}": {error ?? translate("không tồn tại")}
        </div>
        <Link to="/datasets" className="btn">{translate("← Về danh sách dataset")}</Link>
      </div>
    );
  }

  const synthetic = dataset.is_synthetic ? syntheticSummary(dataset.metadata) : null;
  const readiness = READINESS_BY_KEY.get(dataset.readiness);
  const sensitivity = SENSITIVE_VISIBILITY_BY_KEY.get(dataset.visibility);
  const isSnapshot = versionContext.kind === "frozen";
  const matchingVersionStats = isSnapshot && !versionStatsQuery.isError ? versionStatsQuery.data : null;
  const displayedAssets = isSnapshot ?
    matchingVersionStats?.member_count ?? null :
    dataset.n_assets;
  const displayedLabeled = isSnapshot ?
    matchingVersionStats?.labeled_member_count ?? null :
    dataset.n_labeled_assets;
  const displayedUnlabeled = isSnapshot ?
    matchingVersionStats?.unlabeled_member_count ?? null :
    dataset.n_unlabeled_assets;
  const displayedAnnotationSets = isSnapshot ?
    matchingVersionStats?.annotation_set_count ?? null :
    dataset.n_annotation_sets;
  const coverage = displayedAssets !== null && displayedLabeled !== null ?
    labelCoverage(displayedLabeled, displayedAssets) :
    null;
  const slugParts = dataset.slug.split("/");
  const repositoryName = slugParts[slugParts.length - 1];

  return (
    <div className="detail-shell" aria-busy={datasetQuery.isFetching}>
      {versionStatsQuery.isError && <div className="error-banner" role="alert">{`${translate("Không tải được thống kê phiên bản:")} `}{versionStatsQuery.error.message}</div>}
      <header className="detail-header">
        <div className="detail-header-inner">
          {/* Ba tầng dọc (dòng repo → mô tả → hàng facet) chiếm 196px trước
              khi tới nội dung — 22% khung nhìn cho phần đầu trang. Gộp còn
              hai: tên + trạng thái trên một hàng, facet kỹ thuật nối vào
              dòng mô tả. */}
          <div className="detail-repository-line">
            <Icon name="stack" />
            <h1>
              <span>{translate("Datasets:")}</span>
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
              <Link to={`/examples/${dataset.dataset_id}`} className="detail-facet detail-facet-link"
                data-testid="dataset-example-library">{translate("Thư viện mẫu")}</Link>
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
              {dataset.description || translate("Dataset chưa có mô tả.")}
            </p>

            <div className="detail-facets" aria-label={translate("Dataset metadata")}>
              {dataset.task_categories.length > 0 && (
                <div className="detail-facet-group">
                  <span>{translate("Tasks:")}</span>
                  {dataset.task_categories.map((task) => (
                    <span className="detail-facet" key={task}><Icon name="bbox" />{task}</span>
                  ))}
                </div>
              )}
              {dataset.modalities.length > 0 && (
                <div className="detail-facet-group">
                  <span>{translate("Modalities:")}</span>
                  {dataset.modalities.map((modality) => (
                    <span className="detail-facet" key={modality}><Icon name="image" />{modality}</span>
                  ))}
                </div>
              )}
              {dataset.languages.length > 0 && (
                <div className="detail-facet-group">
                  <span>{translate("Languages:")}</span>
                  {dataset.languages.map((language) => (
                    <span className="detail-facet" key={language}><Icon name="globe" />{language}</span>
                  ))}
                </div>
              )}
              <div className="detail-facet-group">
                <span>{translate("Size:")}</span>
                <span className="detail-facet">{dataset.size_bucket}</span>
              </div>
              {dataset.license && (
                <div className="detail-facet-group">
                  <span>{translate("License:")}</span>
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
              items: group.items.filter((item) => item.key !== "synthetic" || synthetic !== null).map((item) => ({
                key: item.key,
                label: item.label,
                icon: <Icon name={item.icon} color={item.iconColor} />,
                badge:
                  item.key === "sources" ?
                    pendingSourcesError !== null ?
                      "!" :
                      pendingSources :
                    null,
                badgeTitle:
                  item.key === "sources" ?
                    (pendingSourcesError ??
                      formatMessage("{0} nguồn đang chờ bạn duyệt file", [String(pendingSources)])) :
                    undefined,
              })),
            }))}
            active={tab}
            onSelect={(key) => openDefaultTab(key as TabKey)}
            className="dataset-detail-side-nav"
          />
        </aside>
        <main className={`detail-content-panel${tab !== "labeling" && tab !== "annotations" ? " hub-detail-content" : ""}`} data-testid={`dataset-content-${tab}`}>
          {tab === "viewer" && (
            <ViewerTab
              datasetId={dataset.dataset_id}
              totalRows={dataset.n_assets}
              onUpdated={refreshDataset}
              onAssignment={() => openDefaultTab("labeling")}
              versionContext={versionContext}
              onVersionContextChange={setVersionContext}
              synthetic={synthetic}
              initialForm={searchParams.get("form") ?? ""}
              prelabelRunId={prelabelRunId}
              onPrelabelRunChange={setPrelabelRun}
            />
          )}
          {tab === "synthetic" && (synthetic ?
            <SyntheticTab synthetic={synthetic} assetCount={dataset.n_assets} onOpenForm={openFormInViewer} /> :
            <div className="empty-state">{translate("Dataset này không có thông tin synthetic.")}</div>)}
          {tab === "studio" && <DataStudioTab datasetId={dataset.dataset_id} versionContext={versionContext}
            onVersionContextChange={setVersionContext} onUpdated={refreshDataset} onAssignment={() => openDefaultTab("labeling")} />}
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
            />
          )}
          {tab === "activity" && <ActivityTab datasetId={dataset.dataset_id} />}
          {tab === "members" && <WorkforceTab dataset={dataset} />}
          {tab === "info" && <InfoTab dataset={dataset} onUpdated={setDataset} />}
        </main>

        {tab !== "studio" && tab !== "members" && <aside className={`panel side-panel${versionStatsLoading ? " syncing" : ""}`} aria-busy={versionStatsLoading}>
          <div className="side-panel-heading">
            <h2>{dataset.pretty_name}</h2>
          </div>
          <button
            type="button"
            className="side-download-btn"
            data-testid="dataset-download-open"
            onClick={() => setDownloading(true)}
          >
            <span className="side-download-icon"><Icon name="download" /></span>
            <span className="side-download-copy">
              <strong>{translate("Tải dataset")}</strong>
              <small>{translate("ZIP trực tiếp hoặc CLI")}</small>
            </span>
            <span className="side-download-arrow" aria-hidden="true"><Icon name="arrow" /></span>
          </button>
          <div className="side-coverage">
            <div>
              <span>{translate("Độ phủ nhãn")}</span>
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
              <span>{translate("Ảnh")}</span>
              <strong>{displayedAssets?.toLocaleString() ?? "—"}</strong>
            </div>
            <div className="side-stat">
              <span>{translate("Đã có nhãn")}</span>
              <strong>{displayedLabeled?.toLocaleString() ?? "—"}</strong>
            </div>
            {displayedUnlabeled !== null && displayedUnlabeled > 0 ? (
              <button
                type="button"
                className="side-stat side-stat-action"
                onClick={() => openDefaultTab("labeling")}
                title={translate("Mở tab Gán nhãn")}
              >
                <span>{translate("Chưa có nhãn")}</span>
                <strong>{displayedUnlabeled.toLocaleString(intlLocale)}</strong>
              </button>
            ) : (
              <div className="side-stat">
                <span>{translate("Chưa có nhãn")}</span>
                <strong>{displayedUnlabeled?.toLocaleString() ?? "—"}</strong>
              </div>
            )}
            <div className="side-stat">
              <span>{translate("Bộ nhãn")}</span>
              <strong>{displayedAnnotationSets ?? "—"}</strong>
            </div>
            <div className="side-stat">
              <span>{translate("Version đã đóng")}</span>
              <strong>{dataset.n_frozen_versions}</strong>
            </div>
          </div>
          <dl className="side-facts">
            <div>
              <dt>{translate("Kiểm soát truy cập")}</dt>
              <dd title={GATED_BY_KEY.get(dataset.gated)?.hint}>
                {GATED_BY_KEY.get(dataset.gated)?.label ?? dataset.gated}
              </dd>
            </div>
            <div>
              <dt>{translate("Cập nhật")}</dt>
              <dd>
                <time dateTime={dataset.updated_at}>
                  {new Date(dataset.updated_at).toLocaleDateString(intlLocale)}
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
