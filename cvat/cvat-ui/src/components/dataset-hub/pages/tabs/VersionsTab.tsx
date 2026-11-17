import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useLocation } from "react-router";
import { Alert, Tag } from "antd";
import {
  ArrowRightOutlined, PlusOutlined, RollbackOutlined, WarningOutlined,
} from "@ant-design/icons";
import { useEffect, useState } from "react";
import { useCurrentUser } from "../../api/useCurrentUser";
import VersionReleaseActions from "./VersionReleaseActions";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import { useDatasetVersions, useDatasetWorkingState } from "../../api/useDatasetQueries";
import type { DatasetResponse } from "../../api/types";
import { Icon } from "../../components/hf/icons";
import FreezeVersionDialog from "./FreezeVersionDialog";
import CompareVersionsDialog from "./CompareVersionsDialog";
import RevertVersionDialog from "./RevertVersionDialog";
import "./versions-tab.css";

export default function VersionsTab({
  dataset,
  datasetId,
  datasetName,
  onVersionFrozen,
  onOpenInViewer,
  onOpenWorking,
}: {
  dataset: DatasetResponse;
  datasetId: string;
  datasetName: string;
  onVersionFrozen: () => void;
  onOpenInViewer: (datasetVersion: string) => void;
  onOpenWorking: () => void;
}): React.JSX.Element {
  const user = useCurrentUser();
  const location = useLocation();
  const reviewTarget = new URLSearchParams(location.search).get("review");
  const versionsQuery = useDatasetVersions(datasetId);
  const workingQuery = useDatasetWorkingState(datasetId);
  const items = versionsQuery.data ?? [];
  const loading = versionsQuery.isPending || workingQuery.isPending;
  const error = versionsQuery.error?.message ?? workingQuery.error?.message;
  const [freezing, setFreezing] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [comparing, setComparing] = useState<[string, string] | null>(null);
  const working = workingQuery.data;
  const canRevert = user?.is_admin === true || user?.display_name === dataset.owner;
  const [restoring, setRestoring] = useState<string | null>(null);

  function load(): void {
    void versionsQuery.refetch();
    void workingQuery.refetch();
  }

  useEffect(() => {
    if (!loading && reviewTarget) {
      document.getElementById(`version-review-${reviewTarget}`)?.scrollIntoView({ block: "center" });
    }
  }, [loading, reviewTarget]);

  function toggleSelected(dataset_version: string): void {
    setSelected((previous) => {
      if (previous.includes(dataset_version)) {
        return previous.filter((value) => value !== dataset_version);
      }
      if (previous.length >= 2) return [previous[1], dataset_version];
      return [...previous, dataset_version];
    });
  }

  const latest =
    items.length === 0 ?
      null :
      items.reduce((current, item) => (item.created_at > current.created_at ? item : current),
      );

  // Chênh lệch giữa Live và snapshot mới nhất. 0 = snapshot còn khớp.
  const drift = latest ? dataset.n_assets - latest.member_count : 0;

  return (
    <section className="versions-panel version-workspace" data-testid="dataset-versions">
      <DatasetTabHeader title={translate("Phiên bản")} description={null}
        actions={<button type="button" className="btn primary" onClick={() => setFreezing(true)} data-testid=
          "dataset-freeze-open"><PlusOutlined aria-hidden />{` ${translate("Tạo phiên bản")}`}</button>} />

      {working?.reverting_to && !working.reverting_to.startsWith("@update/") && <Alert type="warning" showIcon
        message={formatMessage("Khôi phục về {0} chưa hoàn tất", [String(working.reverting_to)])}
        description={translate("Dữ liệu đang được khóa để tránh lệch nhãn. Tiếp tục khôi phục để hoàn tất.")}
        action={canRevert && <button className="btn" type="button" onClick={() => setRestoring(working.reverting_to)}>{translate("Tiếp tục khôi phục")}</button>} />}
      {!loading && !error && items.length > 0 && (
        <>
          <div className="versions-overview">
            <div><span>{translate("Tổng phiên bản")}</span><strong>{items.length}</strong></div>
            <div><span>{translate("Mới nhất")}</span><strong>{latest?.dataset_version ?? "—"}</strong></div>
            <div>
              <span>{translate("Ảnh trong bản mới nhất")}</span>
              <strong>{latest?.member_count.toLocaleString() ?? "—"}</strong>
            </div>
          </div>

          {/* Sau mỗi lượt ingest, Live có thêm ảnh mà snapshot mới nhất
              không có — trạng thái bình thường, nhưng trước đây không chỗ
              nào nói ra, nên dễ tưởng snapshot vẫn phản ánh dữ liệu hiện
              tại. Cả hai con số đều đã có sẵn, không gọi thêm API. */}
          {drift !== 0 && (
            <p className="versions-drift">
              <Icon name="spark" />
              {drift > 0 ? (
                <span>{`${translate("Live đang có thêm")} `}<strong>{drift.toLocaleString(intlLocale)}{` ${translate("ảnh")}`}</strong>{` ${translate("so với")}`}{" "}
                  {latest?.dataset_version}{translate(". Đóng băng phiên bản mới nếu muốn train trên dữ liệu hiện tại.")}</span>
              ) : (
                <span>{`${translate("Live đang ít hơn")} `}<strong>{Math.abs(drift).toLocaleString(intlLocale)}{` ${translate("ảnh")}`}</strong>{` ${translate("so với")} `}{latest?.dataset_version}{` ${translate("— có ảnh đã bị gỡ sau lần đóng băng đó.")}`}</span>
              )}
            </p>
          )}
        </>
      )}

      {loading && (
        <div className="versions-loading" aria-label={translate("Đang tải version")}>
          <i /><i /><i />
        </div>
      )}
      {error && (
        <div className="error-banner">{translate("Lỗi gọi /v1/versions/")}{datasetId}: {error}</div>
      )}
      {!loading && !error && items.length === 0 && (
        <div className="versions-empty">
          <span><Icon name="stack" /></span>
          <strong>{translate("Chưa có phiên bản")}</strong>
          <button type="button" className="btn primary" onClick={() => setFreezing(true)}>{translate("+ Tạo phiên bản đầu tiên")}</button>
        </div>
      )}

      {!loading && !error && items.length > 0 && (
        <>
          <div className={`version-comparison ${selected.length > 0 ? "has-selection" : ""}`}>
            <div className="version-comparison-prompt">
              <span>{translate("Chọn 2 phiên bản để so sánh")}</span>
              <strong>{selected.length}/2</strong>
            </div>
            <div className="version-comparison-selection">
              {selected.map((version) => <span key={version} title={version}>{version}</span>)}
            </div>
            <button
              type="button"
              className="btn"
              data-testid="version-compare-open"
              disabled={selected.length !== 2}
              onClick={() => {
                if (selected.length === 2) setComparing([selected[0], selected[1]]);
              }}
            >{translate("So sánh")}</button>
          </div>

          <div className="versions-list">
            {items.map((item) => {
              const isSelected = selected.includes(item.dataset_version);
              return (
                <article
                  id={`version-review-${item.dataset_version}`}
                  className={`version-entry ${isSelected || reviewTarget === item.dataset_version ? "is-selected" :
                    ""}`}
                  key={item.dataset_version}
                  data-testid={`version-card-${item.dataset_version}`}
                >
                  <label className="version-entry-check">
                    <input
                      data-testid={`version-select-${item.dataset_version}`}
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => toggleSelected(item.dataset_version)}
                      aria-label={formatMessage("Chọn {0} để so sánh", [String(item.dataset_version)])}
                    />
                    <span>{isSelected && <Icon name="check" />}</span>
                  </label>

                  <div className="version-entry-body">
                    <div className="version-entry-heading">
                      <h3>{item.dataset_version}</h3>
                      {item.dataset_version === latest?.dataset_version && (
                        <span className="version-entry-latest">{translate("Mới nhất")}</span>
                      )}
                    </div>
                    <div className="version-entry-status">
                      <Tag color={item.release_status === "approved" ? "green" :
                        item.release_status === "rejected" ? "red" : "gold"}>
                        {item.release_status === "approved" ? translate("Được dùng cho train") :
                          item.release_status === "rejected" ? translate("Không phát hành") : "Chờ duyệt"}
                      </Tag>
                      <span className="version-entry-frozen">{item.frozen ? translate("Đã chốt") : "Nháp"}</span>
                      {item.pending_annotation_sets !== null && item.pending_annotation_sets > 0 &&
                        <span className="version-entry-warning"><WarningOutlined
                          aria-hidden />{` ${translate("Có nhãn chưa duyệt lúc chốt")}`}</span>}
                    </div>
                    <dl className="version-entry-meta">
                      <div><dt>{translate("Ảnh")}</dt><dd>{item.member_count.toLocaleString(intlLocale)}</dd></div>
                      <div><dt>{translate("Tạo bởi")}</dt><dd>{item.created_by}</dd></div>
                      <div><dt>{translate("Ngày tạo")}</dt><dd><time dateTime={item.created_at}>{
                        new Date(item.created_at).toLocaleString(intlLocale, { dateStyle: "short", timeStyle: "short" },
                        )}</time></dd></div>
                    </dl>
                    {item.reviewed_at && <div className="version-entry-review">
                      <p>{item.reviewed_by} · <time dateTime={item.reviewed_at}>{
                        new Date(item.reviewed_at).toLocaleString(intlLocale, {
                          dateStyle: "short",
                          timeStyle:
                         "short",
                        })}</time></p>
                      {item.review_note && <p className="version-entry-review-note">{item.review_note}</p>}
                    </div>}
                  </div>

                  <footer className="version-entry-actions">
                    <button type="button" className="btn" data-testid={`version-view-${item.dataset_version}`}
                      onClick={() => onOpenInViewer(item.dataset_version)}>{`${translate("Xem dữ liệu")} `}<ArrowRightOutlined aria-hidden />
                    </button>
                    <VersionReleaseActions item={item} isAdmin={user?.is_admin === true} onReviewed={load} />
                    {canRevert && <button type="button" className="btn" data-testid={
                      `version-revert-${item.dataset_version}`}
                    disabled={working?.reverting_to != null && working.reverting_to !== item.dataset_version}
                    onClick={() => setRestoring(item.dataset_version)}>
                      <RollbackOutlined />{` ${translate("Khôi phục về đây")}`}</button>}
                    <details className="hub-tab-technical version-entry-technical">
                      <summary>{translate("Chi tiết kỹ thuật")}</summary>
                      <dl><dt>{translate("Watermark")}</dt><dd>#{item.seq_watermark.toLocaleString(intlLocale)}</dd>
                        <dt>{translate("Content digest")}</dt><dd>{item.content_digest}</dd></dl>
                    </details>
                  </footer>
                </article>
              );
            })}
          </div>
        </>
      )}

      {freezing && (
        <FreezeVersionDialog
          dataset={dataset}
          datasetId={datasetId}
          datasetName={datasetName}
          onClose={() => setFreezing(false)}
          onFrozen={() => {
            setFreezing(false);
            load();
            onVersionFrozen();
          }}
        />
      )}

      {comparing && (
        <CompareVersionsDialog
          datasetId={datasetId}
          versionA={comparing[0]}
          versionB={comparing[1]}
          onClose={() => setComparing(null)}
        />
      )}

      {restoring && (
        <RevertVersionDialog
          datasetId={datasetId}
          sourceVersion={restoring}
          onClose={() => setRestoring(null)}
          onReverted={() => {
            setRestoring(null);
            load();
            onVersionFrozen();
            onOpenWorking();
          }}
        />
      )}
    </section>
  );
}
