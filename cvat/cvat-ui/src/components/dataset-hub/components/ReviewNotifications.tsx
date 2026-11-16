import { useEffect, useState } from "react";
import {
  Alert, Badge, Button, Empty, Pagination, Popover, Segmented, Spin, Tabs, Tag,
} from "antd";
import {
  BellOutlined, CheckOutlined, FileProtectOutlined, MessageOutlined, ReloadOutlined, RightOutlined,
} from "@ant-design/icons";
import { useHistory } from "react-router";
import {
  getPendingVersionReviews, getWorkNotifications, PendingVersionReview, readWorkInbox,
  readWorkNotification, WorkInbox, WorkNotification, workNotificationTitles,
} from "../api/client";
import "../../header/review-notifications.scss";

const stages = { annotation: "Đang gán nhãn", validation: "Chờ review", acceptance: "Chờ nghiệm thu" };

export default function ReviewNotifications({ administrator }: { administrator: boolean }): React.JSX.Element {
  const history = useHistory();
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [tab, setTab] = useState("work");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [work, setWork] = useState<WorkInbox | null>(null);
  const [versions, setVersions] = useState<{ total: number; items: PendingVersionReview[] } | null>(null);
  const [workError, setWorkError] = useState<string | null>(null);
  const [versionError, setVersionError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let active = true;
    let running = false;
    async function load(): Promise<void> {
      if (running || document.hidden) return;
      running = true;
      try {
        const [inbox, reviews] = await Promise.allSettled([
          getWorkNotifications(tab === "work" ? (page - 1) * 20 : 0, unreadOnly),
          administrator ? getPendingVersionReviews(tab === "versions" ? (page - 1) * 20 : 0) : Promise.resolve(null),
        ]);
        if (active) {
          if (inbox.status === "fulfilled") {
            setWork(inbox.value); setWorkError(null);
            if (page > 1 && tab === "work" && inbox.value.items.length === 0) setPage(1);
          } else setWorkError(String(inbox.reason));
          if (reviews.status === "fulfilled") {
            setVersions(reviews.value); setVersionError(null);
            if (page > 1 && tab === "versions" && reviews.value?.items.length === 0) setPage(1);
          } else setVersionError(String(reviews.reason));
        }
      } finally { running = false; }
    }
    void load();
    const timer = window.setInterval(() => { void load(); }, 15000);
    const reload = (): void => { void load(); };
    window.addEventListener("focus", reload);
    document.addEventListener("visibilitychange", reload);
    window.addEventListener("hub-version-reviewed", reload);
    return () => {
      active = false; window.clearInterval(timer);
      window.removeEventListener("focus", reload);
      document.removeEventListener("visibilitychange", reload);
      window.removeEventListener("hub-version-reviewed", reload);
    };
  }, [page, refresh, open, tab, unreadOnly, administrator]);

  async function openWork(item: WorkNotification): Promise<void> {
    setBusy(true); setActionError(null);
    try {
      await readWorkNotification(item.id);
      const params = new URLSearchParams();
      if (item.frame !== null) params.set("frame", String(item.frame));
      if (item.issue_id !== null) params.set("issue", String(item.issue_id));
      // Native beforeunload protection preserves unsaved annotation work.
      window.location.assign(`/tasks/${item.task_id}/jobs/${item.job_id}?${params}`);
    } catch (reason) {
      setActionError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  async function markAll(): Promise<void> {
    if (work?.latest_id === null || work?.latest_id === undefined) return;
    setBusy(true); setActionError(null);
    try {
      await readWorkInbox(work.latest_id);
      setRefresh((value) => value + 1);
    } catch (reason) {
      setActionError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  const workList = <>
    <div className="hub-notification-filters">
      <Segmented size="small" value={unreadOnly ? "unread" : "all"} data-testid="work-notifications-filter"
        options={[{ label: "Tất cả", value: "all" }, { label: "Chưa đọc", value: "unread" }]}
        onChange={(value) => { setUnreadOnly(value === "unread"); setPage(1); }} />
      <Button type="text" size="small" icon={<CheckOutlined />} data-testid="work-notifications-read-all"
        disabled={busy || !work?.unread} onClick={() => { void markAll(); }}>Đọc tất cả</Button>
    </div>
    {work === null ? <Spin /> : <>
      {work.items.length === 0 && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Không có thông báo công việc" />}
      <div className="hub-review-notifications-list">{work.items.map((item) => <button type="button"
        className={`hub-review-notification${item.read_at === null ? " is-unread" : ""}`} key={item.id}
        data-testid={`work-notification-${item.id}`} data-kind={item.kind} data-frame={item.frame}
        data-read={item.read_at !== null} disabled={busy} onClick={() => { void openWork(item); }}>
        <span className="hub-review-notification-icon">{item.issue_id === null ? <FileProtectOutlined /> : <MessageOutlined />}</span>
        <span className="hub-review-notification-copy">
          <strong>{workNotificationTitles[item.kind]}</strong>
          <span title={item.task_name}>{item.dataset_name}</span>
          <small>Job #{item.job_id}{item.frame === null ? "" : ` · Frame ${item.frame}`}
            {item.issue_id === null ? "" : ` · Issue #${item.issue_id}`}</small>
          {item.message && <span className="hub-notification-message">{item.message}</span>}
          <span className="hub-notification-status"><Tag>{item.state === "completed" ? "Đã nghiệm thu" :
            item.state === "rejected" ? "Cần sửa" : stages[item.stage]}</Tag>
          {item.issue_resolved !== null && <Tag>{item.issue_resolved ? "Issue đã đóng" : "Issue đang mở"}</Tag>}</span>
          <small>{item.actor && `${item.actor} · `}{new Date(item.created_at).toLocaleString("vi-VN")}</small>
        </span>
        <RightOutlined />
      </button>)}</div>
      {work.total > 20 && <Pagination simple current={page} pageSize={20} total={work.total} onChange={setPage} />}
    </>}
  </>;
  const versionList = versions === null ? <Spin /> : <>
    {versions.items.length === 0 && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Không có phiên bản chờ duyệt" />}
    <div className="hub-review-notifications-list">{versions.items.map((item) => <button type="button"
      className="hub-review-notification" key={`${item.dataset_id}/${item.dataset_version}`}
      data-testid={`hub-notification-${item.dataset_id}-${item.dataset_version}`} onClick={() => {
        setOpen(false);
        history.push(`/datasets/${item.dataset_id}?tab=versions&review=${encodeURIComponent(item.dataset_version)}`);
      }}>
      <span className="hub-review-notification-icon"><FileProtectOutlined /></span>
      <span className="hub-review-notification-copy"><strong>{item.dataset_name}</strong>
        <span>{item.dataset_version} · {item.member_count.toLocaleString()} ảnh</span>
        <small>{item.created_by} · {new Date(item.created_at).toLocaleString("vi-VN")}</small></span><RightOutlined />
    </button>)}</div>
    {versions.total > 20 && <Pagination simple current={page} pageSize={20}
      total={versions.total} onChange={setPage} />}
  </>;
  const count = (work?.unread ?? 0) + (versions?.total ?? 0);
  const loadError = tab === "work" ? workError : versionError;
  return <Popover trigger="click" placement="bottomRight" open={open} onOpenChange={setOpen}
    overlayClassName="hub-review-popover" content={<div className="hub-review-notifications" data-testid="hub-notifications-panel">
      <div className="hub-review-notifications-heading"><strong>Thông báo</strong>
        <Button type="text" icon={<ReloadOutlined />} aria-label="Làm mới thông báo" data-testid="hub-notifications-refresh"
          onClick={() => setRefresh((value) => value + 1)} /></div>
      {(loadError || actionError) && <Alert type="error" showIcon message="Không hoàn tất thao tác thông báo"
        description={actionError ?? loadError} />}
      {administrator ? <Tabs activeKey={tab} onChange={(value) => { setTab(value); setPage(1); }} items={[
        { key: "work", label: `Công việc (${work?.unread ?? 0})`, children: workList },
        { key: "versions", label: `Phiên bản (${versions?.total ?? 0})`, children: versionList },
      ]} /> : workList}
    </div>}>
    <Button type="text" className="hub-notifications-bell" data-testid="hub-notifications-bell"
      aria-label={workError || versionError ? "Thông báo: lỗi tải danh sách" : `Thông báo: ${count} mục chưa đọc hoặc chờ duyệt`}
      aria-expanded={open}>
      <Badge count={workError || versionError ? "!" : count} size="small" overflowCount={99}><BellOutlined /></Badge>
    </Button>
  </Popover>;
}
