import { useLocation } from "react-router";
import { Alert, Tag } from "antd";
import { RollbackOutlined } from "@ant-design/icons";
import { useCurrentUser } from "../../api/useCurrentUser";
import VersionReleaseActions from "./VersionReleaseActions";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import { useEffect, useState } from "react";
import { ApiError, listDatasetVersions, getWorkingState } from "../../api/client";
import type { DatasetResponse, VersionResponse, WorkingState } from "../../api/types";
import { Icon } from "../../components/hf/icons";
import FreezeVersionDialog from "./FreezeVersionDialog";
import CompareVersionsDialog from "./CompareVersionsDialog";
import RevertVersionDialog from "./RevertVersionDialog";

function splitColor(split: string): string {
  if (split.toLowerCase() === "train") return "#2f8cff";
  if (split.toLowerCase() === "val" || split.toLowerCase() === "validation") return "#6f5cff";
  if (split.toLowerCase() === "test") return "#3fbf86";
  return "#f5c243";
}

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
}) {
  const user = useCurrentUser();
  const location = useLocation();
  const reviewTarget = new URLSearchParams(location.search).get("review");
  const [items, setItems] = useState<VersionResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [freezing, setFreezing] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [comparing, setComparing] = useState<[string, string] | null>(null);
  const [working, setWorking] = useState<WorkingState | null>(null);
  const canRevert = user?.is_admin === true || user?.display_name === dataset.owner;
  const [restoring, setRestoring] = useState<string | null>(null);

  function load() {
    setLoading(true);
    setError(null);
    Promise.all([listDatasetVersions(datasetId), getWorkingState(datasetId)])
      .then(([response, state]) => { setItems(response); setWorking(state); })
      .catch((err) => {
        setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      })
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId]);

  useEffect(() => {
    if (!loading && reviewTarget) {
      document.getElementById(`version-review-${reviewTarget}`)?.scrollIntoView({ block: "center" });
    }
  }, [loading, reviewTarget]);

  function toggleSelected(dataset_version: string) {
    setSelected((previous) => {
      if (previous.includes(dataset_version)) {
        return previous.filter((value) => value !== dataset_version);
      }
      if (previous.length >= 2) return [previous[1], dataset_version];
      return [...previous, dataset_version];
    });
  }

  const latest =
    items.length === 0
      ? null
      : items.reduce((current, item) =>
          item.created_at > current.created_at ? item : current,
        );

  // Chênh lệch giữa Live và snapshot mới nhất. 0 = snapshot còn khớp.
  const drift = latest ? dataset.n_assets - latest.member_count : 0;

  return (
    <section className="versions-panel">
      <DatasetTabHeader title="Phiên bản" description="Tạo phiên bản cố định, sau đó admin duyệt để dùng cho train."
        actions={<button type="button" className="btn primary" onClick={() => setFreezing(true)} data-testid="dataset-freeze-open">+ Tạo phiên bản</button>} />

      {working?.reverting_to && !working.reverting_to.startsWith("@update/") && <Alert type="warning" showIcon message={`Khôi phục về ${working.reverting_to} chưa hoàn tất`}
        description="Dữ liệu đang được khóa để tránh lệch nhãn. Tiếp tục khôi phục để hoàn tất."
        action={canRevert && <button className="btn" type="button" onClick={() => setRestoring(working.reverting_to)}>Tiếp tục khôi phục</button>} />}
      {!loading && !error && items.length > 0 && (
        <>
          <div className="versions-overview">
            <div><span>Tổng phiên bản</span><strong>{items.length}</strong></div>
            <div><span>Mới nhất</span><strong>{latest?.dataset_version ?? "—"}</strong></div>
            <div>
              <span>Ảnh trong bản mới nhất</span>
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
                <span>
                  Live đang có thêm <strong>{drift.toLocaleString("vi-VN")} ảnh</strong> so với{" "}
                  {latest?.dataset_version}. Đóng băng phiên bản mới nếu muốn train trên dữ liệu
                  hiện tại.
                </span>
              ) : (
                <span>
                  Live đang ít hơn <strong>{Math.abs(drift).toLocaleString("vi-VN")} ảnh</strong> so
                  với {latest?.dataset_version} — có ảnh đã bị gỡ sau lần đóng băng đó.
                </span>
              )}
            </p>
          )}
        </>
      )}

      {loading && (
        <div className="versions-loading" aria-label="Đang tải version">
          <i /><i /><i />
        </div>
      )}
      {error && (
        <div className="error-banner">Lỗi gọi /v1/versions/{datasetId}: {error}</div>
      )}
      {!loading && !error && items.length === 0 && (
        <div className="versions-empty">
          <span><Icon name="stack" /></span>
          <strong>Chưa có phiên bản</strong>
          <p>Lưu mốc ảnh và nhãn hiện tại, kể cả các job đang làm dở.</p>
          <button type="button" className="btn primary" onClick={() => setFreezing(true)}>
            + Tạo phiên bản đầu tiên
          </button>
        </div>
      )}

      {!loading && !error && items.length > 0 && (
        <>
          <div className={`version-compare-bar ${selected.length > 0 ? "visible" : ""}`}>
            <div>
              <Icon name="stack" />
              <span>Chọn 2 phiên bản để so sánh</span>
              <strong>{selected.length}/2</strong>
            </div>
            <div className="version-selected-list">
              {selected.map((version) => <span key={version}>{version}</span>)}
            </div>
            <button
              type="button"
              className="btn"
              data-testid="version-compare-open"
              disabled={selected.length !== 2}
              onClick={() => {
                if (selected.length === 2) setComparing([selected[0], selected[1]]);
              }}
            >
              So sánh
            </button>
          </div>

          <div className="versions-list">
            {items.map((item) => {
              const isSelected = selected.includes(item.dataset_version);
              return (
                <article
                  id={`version-review-${item.dataset_version}`}
                  className={`version-card ${isSelected || reviewTarget === item.dataset_version ? "selected" : ""}`}
                  key={item.dataset_version}
                  data-testid={`version-card-${item.dataset_version}`}
                >
                  <label className="version-check">
                    <input
                      data-testid={`version-select-${item.dataset_version}`}
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => toggleSelected(item.dataset_version)}
                      aria-label={`Chọn ${item.dataset_version} để so sánh`}
                    />
                    <span>{isSelected && <Icon name="check" />}</span>
                  </label>

                  <div className="version-card-main">
                    <div className="version-card-heading">
                      <span className="version-icon"><Icon name="stack" /></span>
                      <div>
                        <div className="version-name-row">
                          <strong>{item.dataset_version}</strong>
                          <span className={item.frozen ? "badge-frozen" : "version-draft-badge"}>
                            {item.frozen ? "Đã chốt" : "Nháp"}
                          </span>
                          <Tag color={item.release_status === "approved" ? "green" : item.release_status === "rejected" ? "red" : "gold"}>
                            {item.release_status === "approved" ? "Được dùng cho train" : item.release_status === "rejected" ? "Không phát hành" : "Chờ duyệt"}
                          </Tag>
                          {item.pending_annotation_sets !== null && item.pending_annotation_sets > 0 &&
                            <Tag color="orange">Có nhãn chưa duyệt lúc chốt</Tag>}
                          {item.dataset_version === latest?.dataset_version && (
                            <span className="version-latest-badge">Mới nhất</span>
                          )}
                        </div>
                        <p>
                          Tạo bởi <b>{item.created_by}</b> · {new Date(item.created_at).toLocaleString()}
                        </p>
                      </div>
                    </div>

                    {item.reviewed_at && <p className="empty-hint">{item.reviewed_by} · {new Date(item.reviewed_at).toLocaleString()}
                      {item.review_note && <> · {item.review_note}</>}</p>}
                    <div className="version-splits">
                      <div className="version-split-bar" aria-label="Phân bổ tập dữ liệu">
                        {Object.entries(item.split_counts).map(([split, count]) => (
                          <i
                            key={split}
                            style={{
                              width: `${item.member_count === 0 ? 0 : (count / item.member_count) * 100}%`,
                              background: splitColor(split),
                            }}
                          />
                        ))}
                      </div>
                      <div className="version-split-labels">
                        {Object.entries(item.split_counts).map(([split, count]) => (
                          <span key={split}>
                            <i style={{ background: splitColor(split) }} />
                            {split} <strong>{count.toLocaleString()}</strong>
                          </span>
                        ))}
                      </div>
                    </div>

                    <div className="version-card-footer">
                      <div><span>Ảnh</span><strong>{item.member_count.toLocaleString()}</strong></div>
                      <details className="hub-tab-technical">
                        <summary>Chi tiết kỹ thuật</summary>
                        <dl><dt>Watermark</dt><dd>#{item.seq_watermark.toLocaleString()}</dd>
                          <dt>Content digest</dt><dd>{item.content_digest}</dd></dl>
                      </details>
                    </div>
                  </div>

                  <div className="version-card-actions">
                    <VersionReleaseActions item={item} isAdmin={user?.is_admin === true} onReviewed={load} />
                    {canRevert && <button type="button" className="btn version-restore-btn" data-testid={`version-revert-${item.dataset_version}`}
                      disabled={working?.reverting_to != null && working.reverting_to !== item.dataset_version} onClick={() => setRestoring(item.dataset_version)}>
                      <RollbackOutlined /> Khôi phục về đây
                    </button>}
                    <button type="button" className="btn version-viewer-btn" onClick={() => onOpenInViewer(item.dataset_version)}>
                      Xem dữ liệu <span aria-hidden="true">→</span>
                    </button>
                  </div>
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
