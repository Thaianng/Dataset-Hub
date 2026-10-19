import { useEffect, useState } from "react";
import {
  Alert, Badge, Button, Empty, Pagination, Popover, Spin,
} from "antd";
import {
  BellOutlined, FileProtectOutlined, ReloadOutlined, RightOutlined,
} from "@ant-design/icons";
import { useHistory } from "react-router";
import { getPendingVersionReviews, PendingVersionReview } from "../api/client";
import "../../header/review-notifications.scss";

export default function ReviewNotifications(): React.JSX.Element {
  const history = useHistory();
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{ total: number; items: PendingVersionReview[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let active = true;
    let running = false;
    async function load(): Promise<void> {
      if (running) return;
      running = true;
      try {
        const result = await getPendingVersionReviews((page - 1) * 20);
        if (active) {
          setData(result); setError(null);
          if (page > 1 && result.items.length === 0) setPage(1);
        }
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : String(reason));
      } finally { running = false; }
    }
    void load();
    const timer = window.setInterval(() => { void load(); }, 15000);
    const reload = (): void => { void load(); };
    window.addEventListener("focus", reload);
    window.addEventListener("hub-version-reviewed", reload);
    return () => {
      active = false; window.clearInterval(timer);
      window.removeEventListener("focus", reload);
      window.removeEventListener("hub-version-reviewed", reload);
    };
  }, [page, refresh, open]);

  return <Popover trigger="click" placement="bottomRight" open={open} onOpenChange={setOpen}
    overlayClassName="hub-review-popover" content={<div className="hub-review-notifications" data-testid=
      "hub-notifications-panel">
      <div className="hub-review-notifications-heading"><div><strong>Chờ duyệt phiên bản</strong>
        <p>Danh sách chung của quản trị viên</p></div>
      <Button type="text" icon={<ReloadOutlined />} aria-label="Làm mới thông báo" data-testid=
        "hub-notifications-refresh"
      onClick={() => setRefresh((value) => value + 1)} /></div>
      {error ? <Alert type="error" showIcon message="Không tải được thông báo" description={error} /> :
        data === null ? <Spin /> : <>
          {data.items.length === 0 && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description=
            "Không có phiên bản chờ duyệt" />}
          <div className="hub-review-notifications-list">{data.items.map((item) => <button type="button"
            className="hub-review-notification" key={`${item.dataset_id}/${item.dataset_version}`}
            data-testid={`hub-notification-${item.dataset_id}-${item.dataset_version}`}
            onClick={() => {
              setOpen(false);
              history.push(`/datasets/${item.dataset_id}?tab=versions&review=${encodeURIComponent(
                item.dataset_version)}`);
            }}>
            <span className="hub-review-notification-icon"><FileProtectOutlined /></span>
            <span className="hub-review-notification-copy"><strong>{item.dataset_name}</strong>
              <span>{item.dataset_version} · {item.member_count.toLocaleString()} ảnh</span>
              <small>{item.created_by} · {new Date(item.created_at).toLocaleString("vi-VN")}</small></span>
            <RightOutlined />
          </button>)}</div>
          {data.total > 20 && <Pagination simple current={page} pageSize={20} total={data.total} onChange={setPage} />}
        </>}
    </div>}>
    <Button type="text" className="hub-notifications-bell" data-testid="hub-notifications-bell"
      aria-label={error ? "Thông báo: lỗi tải danh sách" : `Thông báo: ${data?.total ?? 0} phiên bản chờ duyệt`}
      aria-expanded={open}>
      <Badge count={error ? "!" : data?.total} size="small" overflowCount={99}><BellOutlined /></Badge>
    </Button>
  </Popover>;
}
