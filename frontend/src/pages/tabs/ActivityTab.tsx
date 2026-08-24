import { useEffect, useState } from "react";
import { ApiError, getDatasetActivity } from "../../api/client";
import type { ActivityItem } from "../../api/types";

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
      return `${item.actor ?? "?"} đã đóng băng version "${detail.dataset_version}" (${detail.member_count} ảnh)`;
    default:
      return item.kind;
  }
}

const KIND_ICON: Record<ActivityItem["kind"], string> = {
  image_batch: "▦",
  annotation_submitted: "📄",
  version_frozen: "❄",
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

  if (loading && items.length === 0) return <div className="empty-state">Đang tải lịch sử…</div>;
  if (error) return <div className="error-banner">Lỗi gọi /v1/datasets/{datasetId}/activity: {error}</div>;
  if (items.length === 0) return <div className="empty-state">Chưa có hoạt động nào được ghi nhận.</div>;

  return (
    <div className="activity-timeline">
      <p className="info-note">
        Ghi nhận từ dữ liệu đã có (upload, nộp nhãn, đóng băng version) — không có bảng
        audit riêng. Lần upload ảnh không có định danh người thực hiện (chỉ có nguồn), vì hệ
        thống hiện chưa có khái niệm người dùng đăng nhập.
      </p>
      <ul>
        {items.map((item, index) => (
          <li key={index} className="activity-item">
            <span className="activity-icon">{KIND_ICON[item.kind]}</span>
            <div>
              <p>{describe(item)}</p>
              <time dateTime={item.at}>{new Date(item.at).toLocaleString()}</time>
            </div>
          </li>
        ))}
      </ul>
      {items.length < total && (
        <div className="load-more-row">
          <button className="btn" onClick={() => load(items.length, true)} disabled={loading}>
            {loading ? "Đang tải..." : "Xem thêm"}
          </button>
        </div>
      )}
    </div>
  );
}
