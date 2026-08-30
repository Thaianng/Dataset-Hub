import { useEffect, useState } from "react";
import { ApiError, listDatasetVersions } from "../../api/client";
import type { VersionResponse } from "../../api/types";
import { Icon } from "../../components/hf/icons";
import FreezeVersionDialog from "./FreezeVersionDialog";
import CompareVersionsDialog from "./CompareVersionsDialog";
import RestoreVersionDialog from "./RestoreVersionDialog";

function splitColor(split: string): string {
  if (split.toLowerCase() === "train") return "#2f8cff";
  if (split.toLowerCase() === "val" || split.toLowerCase() === "validation") return "#6f5cff";
  if (split.toLowerCase() === "test") return "#3fbf86";
  return "#f5c243";
}

export default function VersionsTab({
  datasetId,
  datasetName,
  onVersionFrozen,
  onOpenInViewer,
}: {
  datasetId: string;
  datasetName: string;
  onVersionFrozen: () => void;
  onOpenInViewer: (datasetVersion: string) => void;
}) {
  const [items, setItems] = useState<VersionResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [freezing, setFreezing] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [comparing, setComparing] = useState<[string, string] | null>(null);
  const [restoring, setRestoring] = useState<string | null>(null);

  function load() {
    setLoading(true);
    setError(null);
    listDatasetVersions(datasetId)
      .then((response) => setItems(response))
      .catch((err) => {
        setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      })
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId]);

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

  return (
    <section className="versions-panel">
      <header className="versions-header">
        <div>
          <span>Dataset releases</span>
          <h2>Phiên bản dataset</h2>
          <p>Mỗi phiên bản là một snapshot bất biến của ảnh, split và annotation revisions.</p>
        </div>
        <div className="versions-actions">
          <button type="button" className="btn primary" onClick={() => setFreezing(true)}>
            + Đóng băng phiên bản
          </button>
        </div>
      </header>

      {!loading && !error && items.length > 0 && (
        <div className="versions-overview">
          <div><span>Tổng phiên bản</span><strong>{items.length}</strong></div>
          <div><span>Mới nhất</span><strong>{latest?.dataset_version ?? "—"}</strong></div>
          <div>
            <span>Members mới nhất</span>
            <strong>{latest?.member_count.toLocaleString() ?? "—"}</strong>
          </div>
        </div>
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
          <strong>Chưa có snapshot nào</strong>
          <p>Chốt thay đổi Label Studio rồi đóng băng trạng thái dữ liệu hiện tại.</p>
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
              <span>Chọn 2 version để so sánh</span>
              <strong>{selected.length}/2</strong>
            </div>
            <div className="version-selected-list">
              {selected.map((version) => <span key={version}>{version}</span>)}
            </div>
            <button
              type="button"
              className="btn"
              disabled={selected.length !== 2}
              onClick={() => {
                if (selected.length === 2) setComparing([selected[0], selected[1]]);
              }}
            >
              So sánh version
            </button>
          </div>

          <div className="versions-list">
            {items.map((item) => {
              const isSelected = selected.includes(item.dataset_version);
              return (
                <article
                  className={`version-card ${isSelected ? "selected" : ""}`}
                  key={item.dataset_version}
                >
                  <label className="version-check">
                    <input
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
                            {item.frozen ? "Frozen" : "Draft"}
                          </span>
                          {item.dataset_version === latest?.dataset_version && (
                            <span className="version-latest-badge">Latest</span>
                          )}
                        </div>
                        <p>
                          Tạo bởi <b>{item.created_by}</b> · {new Date(item.created_at).toLocaleString()}
                        </p>
                      </div>
                    </div>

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
                      <div><span>Members</span><strong>{item.member_count.toLocaleString()}</strong></div>
                      <div><span>Watermark</span><strong>#{item.seq_watermark.toLocaleString()}</strong></div>
                      <div className="version-digest">
                        <span>Content digest</span>
                        <strong title={item.content_digest}>{item.content_digest.slice(0, 14)}…</strong>
                      </div>
                    </div>
                  </div>

                  <div className="version-card-actions">
                    <button type="button" className="version-restore-btn" onClick={() => setRestoring(item.dataset_version)}>
                      Tạo bản mới từ đây
                    </button>
                    <button type="button" className="version-viewer-btn" onClick={() => onOpenInViewer(item.dataset_version)}>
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
        <RestoreVersionDialog
          datasetId={datasetId}
          sourceVersion={restoring}
          onClose={() => setRestoring(null)}
          onRestored={(datasetVersion) => {
            setRestoring(null);
            load();
            onVersionFrozen();
            onOpenInViewer(datasetVersion);
          }}
        />
      )}
    </section>
  );
}
