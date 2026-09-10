import DatasetTabHeader from "../../components/DatasetTabHeader";
import { useEffect, useState } from "react";
import { ApiError, getDatasetActivity } from "../../api/client";
import type { ActivityItem } from "../../api/types";
import { Icon, type IconName } from "../../components/hf/icons";

const PAGE_SIZE = 50;

function describe(item: ActivityItem): string {
  const detail = item.detail;
  switch (item.kind) {
    case "image_batch":
      return `${detail.source_system ?? "?"} đã thêm ${detail.n_new ?? 0} ảnh mới` +
        (Number(detail.n_dup_in_lake ?? 0) > 0 ? ` (${detail.n_dup_in_lake} trùng)` : "") +
        (Number(detail.n_corrupt ?? 0) > 0 ? `, ${detail.n_corrupt} lỗi` : "");
    case "annotation_submitted":
      return `${item.actor ?? "?"} đã nộp bộ nhãn ${detail.task}/${detail.annotation_format}`;
    case "version_frozen":
      return `${item.actor ?? "?"} đã tạo phiên bản "${detail.dataset_version}" (${detail.member_count} ảnh)`;
    default:
      return item.kind;
  }
}

const KIND_CONFIG: Record<ActivityItem["kind"], { icon: IconName; label: string; tone: string }> = {
  image_batch: { icon: "image", label: "Dữ liệu ảnh", tone: "blue" },
  annotation_submitted: { icon: "bbox", label: "Nhãn", tone: "violet" },
  version_frozen: { icon: "stack", label: "Phiên bản", tone: "green" },
};

export default function ActivityTab({ datasetId }: { datasetId: string }) {
  const [items, setItems] = useState<ActivityItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  function load(offset: number, append: boolean) {
    setLoading(true);
    setError(null);
    getDatasetActivity(datasetId, { limit: PAGE_SIZE, offset })
      .then((response) => {
        setItems((previous) => (append ? [...previous, ...response.items] : response.items));
        setTotal(response.total);
      })
      .catch((err) => {
        setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      })
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    load(0, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId]);

  return (
    <div className="activity-panel">
      <DatasetTabHeader title="Hoạt động" description="Các lần thêm ảnh, cập nhật nhãn và tạo phiên bản."
        actions={<span className="hub-tab-count">{total.toLocaleString()} sự kiện</span>} />

      {error && <div className="activity-error" role="alert">{error}</div>}

      {loading && items.length === 0 && (
        <div className="activity-empty"><span className="activity-loading-dot" /><strong>Đang tải lịch sử</strong><p>Hệ thống đang lấy các sự kiện mới nhất.</p></div>
      )}

      {!loading && !error && items.length === 0 && (
        <div className="activity-empty"><span><Icon name="clock" /></span><strong>Chưa có hoạt động</strong><p>Các thay đổi của dataset sẽ xuất hiện tại đây.</p></div>
      )}

      {items.length > 0 && (
        <div className="activity-timeline">
          <ul>
            {items.map((item, index) => {
              const config = KIND_CONFIG[item.kind];
              return (
                <li key={`${item.kind}-${item.at}-${index}`} className="activity-item">
                  <span className={`activity-icon ${config.tone}`}><Icon name={config.icon} /></span>
                  <div className="activity-event-copy">
                    <div><span>{config.label}</span><time dateTime={item.at}>{new Date(item.at).toLocaleString("vi-VN")}</time></div>
                    <p>{describe(item)}</p>
                  </div>
                </li>
              );
            })}
          </ul>
          {items.length < total && (
            <div className="activity-load-more">
              <span>Đang hiển thị {items.length} / {total.toLocaleString()} sự kiện</span>
              <button className="btn" onClick={() => load(items.length, true)} disabled={loading}>
                {loading ? "Đang tải…" : "Xem thêm"}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
