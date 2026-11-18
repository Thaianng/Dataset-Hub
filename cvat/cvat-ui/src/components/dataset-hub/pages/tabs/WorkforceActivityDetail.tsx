import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import {
  Alert, Button, Drawer, Empty, Spin, Timeline,
} from "antd";
import { getWorkforceEvents } from "../../api/client";
import type { WorkforceActivity, WorkforceEvent } from "../../api/client";

const labels: Record<string, string> = {
  "save:job": translate("Lưu nhãn"),
  "load:job": translate("Mở job"),
  "update:job": translate("Cập nhật job"),
  "create:shapes": translate("Thêm nhãn"),
  "update:shapes": "Sửa nhãn",
  "delete:shapes": "Xóa nhãn",
  "create:tags": translate("Thêm nhãn phân loại"),
  "update:tags": translate("Sửa nhãn phân loại"),
  "delete:tags": translate("Xóa nhãn phân loại"),
};

export default function WorkforceActivityDetail({
  datasetId, person, days, onClose,
}: {
  datasetId: string; person: WorkforceActivity; days: number; onClose: () => void;
}): JSX.Element {
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{items:WorkforceEvent[];more:boolean} | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string|null>(null);
  useEffect(() => {
    let active = true; setLoading(true); setError(null);
    getWorkforceEvents(datasetId, person.user_id, days, page).then((value) => { if (active)setData(value); })
      .catch((reason) => { if (active)setError(String(reason)); }).finally(() => { if (active)setLoading(false); });
    return () => { active = false; };
  }, [datasetId, person.user_id, days, page]);
  return <Drawer open title={formatMessage("Hoạt động · {0}", [String(person.name)])} width={480} onClose={onClose} rootClassName=
    "dataset-hub-page">
    <p>{days}{` ${translate("ngày gần nhất · Thao tác đã được hệ thống ghi nhận")}`}</p>
    {error && <Alert type="error" showIcon message={error} />}
    <Spin spinning={loading}><div data-testid="workforce-event-list">
      {!error && data?.items.length === 0 && <Empty description={translate("Chưa có thao tác trong khoảng thời gian này.")} />}
      {!error && <Timeline>{data?.items.map((event, index) => <Timeline.Item key={`${event.timestamp}-${index}`}>
        <strong>{labels[event.scope] ?? event.scope}</strong>{event.scope.endsWith(":shapes") ||
           event.scope.endsWith(":tags") ? formatMessage("· {0} nhãn", [String(event.count ?? "—")]) : ""}
        <p className="workforce-secondary">{new Date(event.timestamp).toLocaleString(intlLocale)}</p>
        {event.job_id && event.task_id && <a href={`/tasks/${event.task_id}/jobs/${event.job_id}`}>{translate("Mở job #")}{
          event.job_id}</a>}
      </Timeline.Item>)}</Timeline>}
    </div></Spin>
    <div className="workforce-actions"><Button disabled={loading || page === 1} data-testid="workforce-events-prev"
      onClick={() => setPage(page - 1)}>{translate("Trước")}</Button>
    <Button disabled={loading || !data?.more} data-testid="workforce-events-next" onClick={() => setPage(page +
         1)}>{translate("Tiếp")}</Button></div>
  </Drawer>;
}
