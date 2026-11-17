import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import { useCurrentUser } from "../../api/useCurrentUser";
import { getDatasetActivity } from "../../api/client";
import type { ActivityItem } from "../../api/types";
import { Icon, type IconName } from "../../components/hf/icons";

const PAGE_SIZE = 50;

function describe(item: ActivityItem): string {
  const { detail } = item;
  switch (item.kind) {
    case "image_batch":
      return formatMessage("{0} đã thêm {1} ảnh mới{2}{3}", [String(detail.source_system ?? "?"), String(detail.n_new ?? 0), String(Number(detail.n_dup_in_lake ?? 0) > 0 ? ` (${detail.n_dup_in_lake} trùng)` : ""), String(Number(detail.n_corrupt ?? 0) > 0 ? `, ${detail.n_corrupt} lỗi` : "")]);
    case "annotation_submitted":
      return formatMessage("{0} đã nộp bộ nhãn {1}/{2}", [String(item.actor ?? "?"), String(detail.task), String(detail.annotation_format)]);
    case "version_frozen":
      return formatMessage("{0} đã tạo phiên bản \"{1}\" ({2} ảnh)", [String(item.actor ?? "?"), String(detail.dataset_version), String(detail.member_count)]);
    default:
      return item.kind;
  }
}

const KIND_CONFIG: Record<ActivityItem["kind"], { icon: IconName; label: string; tone: string }> = {
  image_batch: { icon: "image", label: translate("Dữ liệu ảnh"), tone: "blue" },
  annotation_submitted: { icon: "bbox", label: translate("Nhãn"), tone: "violet" },
  version_frozen: { icon: "stack", label: translate("Phiên bản"), tone: "green" },
};

export default function ActivityTab({ datasetId }: { datasetId: string }): React.JSX.Element {
  const user = useCurrentUser();
  const [offset, setOffset] = useState(0);
  const activityQuery = useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "activity", offset],
    queryFn: () => getDatasetActivity(datasetId, { limit: PAGE_SIZE, offset }),
  });
  const items = activityQuery.data?.items ?? [];
  const total = activityQuery.data?.total ?? 0;
  const loading = activityQuery.isFetching;
  const error = activityQuery.error?.message;

  return (
    <div className="activity-panel">
      <DatasetTabHeader title={translate("Hoạt động")} description={null}
        actions={<span className="hub-tab-count">{total.toLocaleString(intlLocale)}{` ${translate("sự kiện")}`}</span>} />

      {error && <div className="activity-error" role="alert">{error}</div>}

      {loading && items.length === 0 && (
        <div className="activity-empty"><span className="activity-loading-dot" /><strong>{translate("Đang tải lịch sử")}</strong><p>{translate("Hệ thống đang lấy các sự kiện mới nhất.")}</p></div>
      )}

      {!loading && !error && items.length === 0 && (
        <div className="activity-empty"><span><Icon name="clock" /></span><strong>{translate("Chưa có hoạt động")}</strong><p>{translate("Các thay đổi của dataset sẽ xuất hiện tại đây.")}</p></div>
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
                    <div><span>{config.label}</span><time dateTime={item.at}>{
                      new Date(item.at).toLocaleString(intlLocale)}</time></div>
                    <p>{describe(item)}</p>
                  </div>
                </li>
              );
            })}
          </ul>
          {(offset > 0 || offset + items.length < total) && (
            <div className="activity-load-more">
              <span>{`${translate("Đang hiển thị")} `}{offset + 1}–{offset + items.length} / {total.toLocaleString(intlLocale)}{` ${translate("sự kiện")}`}</span>
              <button className="btn" data-testid="activity-previous" onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))} disabled={loading || offset === 0}>{translate("Trang trước")}</button>
              <button className="btn" data-testid="activity-next" onClick={() => setOffset(offset + PAGE_SIZE)} disabled={loading || offset + items.length >= total}>
                {loading ? translate("Đang tải…") : translate("Trang sau")}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
