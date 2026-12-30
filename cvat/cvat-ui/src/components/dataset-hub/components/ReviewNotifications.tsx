import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import {
  Alert, Badge, Button, ConfigProvider, Empty, Pagination, Popover, Segmented, Spin, Tabs, Tag,
} from "antd";
import {
  AuditOutlined, BellOutlined, CheckCircleOutlined, CheckOutlined, CloseOutlined, CommentOutlined,
  ExclamationCircleOutlined, EyeInvisibleOutlined, FileAddOutlined, FileProtectOutlined,
  MessageOutlined, QuestionCircleOutlined, RedoOutlined, ReloadOutlined, RightOutlined, SendOutlined,
  WarningOutlined,
} from "@ant-design/icons";
import { useHistory } from "react-router";
import {
  getPendingVersionReviews, getWorkNotifications, PendingVersionReview, readWorkInbox,
  readWorkNotification, WorkInbox, WorkNotification, workNotificationTitles,
} from "../api/client";
import { jobStepLabel } from "../pages/job-steps";
import "../../header/review-notifications.scss";

const appearance: Record<WorkNotification["kind"], {
  icon: React.JSX.Element; tone: "neutral" | "brand" | "attention" | "success";
}> = {
  assigned: { icon: <FileAddOutlined />, tone: "neutral" },
  submitted: { icon: <SendOutlined />, tone: "brand" },
  returned: { icon: <RedoOutlined />, tone: "attention" },
  reviewed: { icon: <AuditOutlined />, tone: "brand" },
  accepted: { icon: <CheckCircleOutlined />, tone: "success" },
  frame_rejected: { icon: <ExclamationCircleOutlined />, tone: "attention" },
  issue_opened: { icon: <MessageOutlined />, tone: "brand" },
  help_requested: { icon: <QuestionCircleOutlined />, tone: "attention" },
  issue_commented: { icon: <CommentOutlined />, tone: "neutral" },
  issue_resolved: { icon: <CheckCircleOutlined />, tone: "success" },
  issue_reopened: { icon: <RedoOutlined />, tone: "attention" },
  view_paused: { icon: <EyeInvisibleOutlined />, tone: "attention" },
  job_flagged: { icon: <WarningOutlined />, tone: "attention" },
  question_asked: { icon: <QuestionCircleOutlined />, tone: "attention" },
  question_answered: { icon: <QuestionCircleOutlined />, tone: "success" },
};

function notificationTime(value: string): string {
  return new Date(value).toLocaleString(intlLocale, {
    day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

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
    // Every open tab polls, and each poll scopes the inbox by permission: closed, a minute is enough since
    // returning to the tab or opening the bell reloads at once.
    const timer = window.setInterval(() => { void load(); }, open ? 15000 : 60000);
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
      if (item.kind === "job_flagged") {
        // One warning can stand for many jobs, so it opens their list. Loading this address from the server would
        // reach the Django administration instead of this page.
        setOpen(false);
        setRefresh((value) => value + 1);
        history.push("/admin/audit");
        return;
      }
      const params = new URLSearchParams();
      if (item.frame !== null) params.set("frame", String(item.frame));
      if (item.issue_id !== null) params.set("issue", String(item.issue_id));
      if (item.kind === "question_asked" || item.kind === "question_answered") params.set("panel", "questions");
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
        options={[{ label: translate("Tất cả"), value: "all" }, { label: translate("Chưa đọc"), value: "unread" }]}
        onChange={(value) => { setUnreadOnly(value === "unread"); setPage(1); }} />
      <Button type="text" size="small" icon={<CheckOutlined />} data-testid="work-notifications-read-all"
        disabled={busy || !work?.unread} onClick={() => { void markAll(); }}>{translate("Đọc tất cả")}</Button>
    </div>
    {work === null ? <Spin /> : <>
      {work.items.length === 0 && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={unreadOnly ? translate("Bạn đã đọc hết thông báo") : translate("Chưa có thông báo công việc")} />}
      <div className="hub-review-notifications-list">{work.items.map((item) => <button type="button"
        className={`hub-review-notification${item.read_at === null ? " is-unread" : ""}`} key={item.id}
        data-testid={`work-notification-${item.id}`} data-kind={item.kind} data-frame={item.frame}
        data-read={item.read_at !== null} data-tone={appearance[item.kind].tone}
        disabled={busy} onClick={() => { void openWork(item); }}>
        <span className="hub-review-notification-icon" aria-hidden="true">{appearance[item.kind].icon}</span>
        <span className="hub-review-notification-copy">
          <span className="hub-notification-kind">{workNotificationTitles[item.kind]}</span>
          <strong title={item.dataset_name}>{item.dataset_name}</strong>
          <span className="hub-notification-context" title={item.task_name}>{translate("Job #")}{item.job_id}{item.frame === null ? "" : ` · Frame ${item.frame}`}
            {item.issue_id === null ? "" : ` · Issue #${item.issue_id}`}</span>
          {item.message && <span className="hub-notification-message">{item.message}</span>}
          <span className="hub-notification-status">
            {item.issue_resolved === null ? <Tag title={translate("Trạng thái hiện tại của job")}
              data-state={item.state === "completed" ? "success" : item.state === "rejected" ? "attention" : "neutral"}>
              {jobStepLabel(item, item.partner)}</Tag> :
              <Tag data-state={item.issue_resolved ? "success" : "attention"}>
                {item.issue_resolved ? translate("Issue đã đóng") : translate("Issue đang mở")}</Tag>}
          </span>
          <span className="hub-notification-footer"><span title={item.actor ?? undefined}>{item.actor}</span>
            <time dateTime={item.created_at} title={new Date(item.created_at).toLocaleString(intlLocale)}>
              {notificationTime(item.created_at)}</time></span>
        </span>
        <span className="hub-notification-trailing">
          {item.read_at === null && <span className="hub-notification-unread" role="img" aria-label={translate("Chưa đọc")} />}
          <RightOutlined aria-hidden="true" />
        </span>
      </button>)}</div>
      {work.total > 20 && <Pagination simple current={page} pageSize={20} total={work.total} onChange={setPage} />}
    </>}
  </>;
  const versionList = versions === null ? <Spin /> : <>
    {versions.items.length === 0 && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Không có phiên bản chờ duyệt")} />}
    <div className="hub-review-notifications-list">{versions.items.map((item) => <button type="button"
      className="hub-review-notification" data-tone="brand" key={`${item.dataset_id}/${item.dataset_version}`}
      data-testid={`hub-notification-${item.dataset_id}-${item.dataset_version}`} onClick={() => {
        setOpen(false);
        history.push(`/datasets/${item.dataset_id}?tab=versions&review=${encodeURIComponent(item.dataset_version)}`);
      }}>
      <span className="hub-review-notification-icon" aria-hidden="true"><FileProtectOutlined /></span>
      <span className="hub-review-notification-copy">
        <span className="hub-notification-kind">{translate("Phiên bản chờ duyệt")}</span>
        <strong title={item.dataset_name}>{item.dataset_name}</strong>
        <span className="hub-notification-message" title={item.dataset_version}>{item.dataset_version}</span>
        <span className="hub-notification-status"><Tag>{item.member_count.toLocaleString(intlLocale)}{` ${translate("ảnh")}`}</Tag></span>
        <span className="hub-notification-footer"><span title={item.created_by}>{item.created_by}</span>
          <time dateTime={item.created_at} title={new Date(item.created_at).toLocaleString(intlLocale)}>
            {notificationTime(item.created_at)}</time></span>
      </span><RightOutlined aria-hidden="true" />
    </button>)}</div>
    {versions.total > 20 && <Pagination simple current={page} pageSize={20}
      total={versions.total} onChange={setPage} />}
  </>;
  const count = (work?.unread ?? 0) + (versions?.total ?? 0);
  const loadError = tab === "work" ? workError : versionError;
  return <ConfigProvider theme={{
    token: {
      colorPrimary: "#e60028",
      colorBgBase: "#fffdf8",
      colorTextBase: "#1f1e19",
      fontFamily: '"Be Vietnam Pro", Inter, ui-sans-serif, system-ui, sans-serif',
    },
  }}><Popover trigger="click" placement="bottomRight" open={open} onOpenChange={setOpen}
      overlayClassName="hub-review-popover" content={<div className="hub-review-notifications" data-testid="hub-notifications-panel">
        <div className="hub-review-notifications-heading">
          <h2>{translate("Thông báo")}{count > 0 && <span className="hub-notification-count">{count}</span>}</h2>
          <div className="hub-notification-actions">
            <Button type="text" icon={<ReloadOutlined />} aria-label={translate("Làm mới thông báo")} data-testid="hub-notifications-refresh"
              onClick={() => setRefresh((value) => value + 1)} />
            <Button type="text" icon={<CloseOutlined />} aria-label={translate("Đóng thông báo")} data-testid="hub-notifications-close"
              onClick={() => setOpen(false)} />
          </div>
        </div>
        {(loadError || actionError) && <Alert type="error" showIcon message={translate("Không hoàn tất thao tác thông báo")}
          description={actionError ?? loadError} />}
        {administrator ? <Tabs activeKey={tab} onChange={(value) => { setTab(value); setPage(1); }} items={[
          {
            key: "work",
            label: <span data-testid="hub-notifications-work-tab">{translate("Công việc")}<span className="hub-notification-tab-count">{work?.unread ?? 0}</span></span>,
            children: workList,
          },
          {
            key: "versions",
            label: <span data-testid="hub-notifications-versions-tab">{translate("Phiên bản")}<span className="hub-notification-tab-count">{versions?.total ?? 0}</span></span>,
            children: versionList,
          },
        ]} /> : workList}
      </div>}>
      <Button type="text" className="hub-notifications-bell" data-testid="hub-notifications-bell"
        aria-label={workError || versionError ? translate("Thông báo: lỗi tải danh sách") : formatMessage("Thông báo: {0} mục chưa đọc hoặc chờ duyệt", [String(count)])}
        aria-expanded={open}>
        <Badge count={workError || versionError ? "!" : count} size="small" overflowCount={99}><BellOutlined /></Badge>
      </Button>
    </Popover></ConfigProvider>;
}
