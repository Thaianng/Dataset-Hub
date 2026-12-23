import { useState } from "react";
import { useSelector } from "react-redux";
import type { CombinedState } from "reducers";
import dayjs, { type Dayjs } from "dayjs";
import {
  Alert, Button, DatePicker, Empty, Grid, InputNumber, Select, Table, Tag, Tooltip,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { intlLocale } from "i18n/language";
import { formatMessage, translate, type Message } from "i18n";
import {
  auditCategories, getAuditLogs, getAuditPeople, type AuditCategory, type AuditEntry, type AuditPage,
} from "../api/client";
import {
  actionLabel, categoryLabels, changeLines, detailSummary,
} from "./audit-format";
import JobAlerts from "./JobAlerts";
import ViewPauses from "./ViewPauses";

const zone = "Asia/Ho_Chi_Minh";
const scopeNotes: Record<AuditPage["scope"], Message> = {
  all: "Toàn bộ hệ thống",
  partner: "Toàn bộ đối tác của bạn",
  team: "Bạn, các nhóm bạn phụ trách và người chưa vào nhóm",
  self: "Hoạt động của bạn",
};

function moment(value: string): string {
  return new Date(value).toLocaleString(intlLocale, {
    timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

/** Vietnam calendar days → the half-open UTC window the API filters on. */
function window(days: [Dayjs, Dayjs]): { start: string; end: string } {
  return {
    start: `${days[0].format("YYYY-MM-DD")}T00:00:00+07:00`,
    end: `${days[1].add(1, "day").format("YYYY-MM-DD")}T00:00:00+07:00`,
  };
}

function Actor({ entry }: { entry: AuditEntry }): JSX.Element {
  const name = entry.actor_name || (entry.action === "auth.login_failed" ? translate("Chưa xác thực") : translate("Hệ thống"));
  return <div className="audit-actor"><strong>{name}</strong>{entry.ip && <small>{entry.ip}</small>}</div>;
}

function Detail({ entry }: { entry: AuditEntry }): JSX.Element {
  const lines = changeLines(entry.detail);
  return <dl className="audit-detail" data-testid={`audit-detail-${entry.key}`}>
    {lines.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}
    {entry.user_agent && <div><dt>User agent</dt><dd>{entry.user_agent}</dd></div>}
    <div><dt>{translate("Nguồn")}</dt><dd>{entry.source}</dd></div>
  </dl>;
}

function Action({ entry }: { entry: AuditEntry }): JSX.Element {
  return <div className="audit-action">
    <Tag data-category={entry.category}>{translate(categoryLabels[entry.category])}</Tag>
    <span>{actionLabel(entry.action)}</span>
  </div>;
}

function Target({ entry }: { entry: AuditEntry }): JSX.Element {
  return <div className="audit-target">
    <span>{entry.target || "—"}</span>
    {entry.subject_name && entry.subject_id !== entry.actor_id && <small>{formatMessage("→ {0}", [entry.subject_name])}</small>}
  </div>;
}

export default function AuditLogView(): JSX.Element {
  const userId = useSelector((state: CombinedState) => state.auth.user?.id);
  const compact = Grid.useBreakpoint().md === false;
  const [days, setDays] = useState<[Dayjs, Dayjs]>([dayjs().subtract(6, "day"), dayjs()]);
  const [category, setCategory] = useState<AuditCategory | undefined>();
  const [actor, setActor] = useState<number | undefined>();
  const [job, setJob] = useState<number | undefined>();
  const filters = {
    ...window(days), category, actor, job, limit: 50,
  };
  const people = useQuery({
    queryKey: ["audit-people", userId], queryFn: ({ signal }) => getAuditPeople(signal), staleTime: 300_000,
  });
  const logs = useInfiniteQuery({
    queryKey: ["audit-logs", userId, filters],
    queryFn: ({ pageParam, signal }) => getAuditLogs({ ...filters, cursor: pageParam ?? undefined }, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    staleTime: 15_000,
  });
  const rows = logs.data?.pages.flatMap((page) => page.items) ?? [];
  const first = logs.data?.pages[0];
  const unavailable = new Set(logs.data?.pages.flatMap((page) => page.unavailable));
  const empty = <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Không có hoạt động trong khoảng này")} />;

  return <section className="audit-log" data-testid="audit-log">
    <header className="partner-section-heading audit-heading">
      <div>
        <h2>{translate("Nhật ký hệ thống")}</h2>
        <p className="partner-activity-note">
          {first ? `${translate(scopeNotes[first.scope])} · ` : ""}{translate("giờ Việt Nam (UTC+7) · lưu 1 năm")}
        </p>
      </div>
      <Button icon={<ReloadOutlined />} aria-label={translate("Làm mới nhật ký hệ thống")} data-testid="audit-refresh"
        loading={logs.isFetching && !logs.isFetchingNextPage} onClick={() => { void logs.refetch(); }} />
    </header>
    {first?.scope === "all" && <><ViewPauses /><JobAlerts /></>}
    <div className="audit-filters">
      <DatePicker.RangePicker value={days} allowClear={false} format="DD/MM/YYYY" data-testid="audit-range"
        aria-label={translate("Khoảng thời gian")}
        disabledDate={(day) => day.isAfter(dayjs(), "day") || day.isBefore(dayjs().subtract(1, "year"), "day")}
        onChange={(value) => {
          // antd ships its own dayjs build; rebuild on the app's instance so state keeps one type.
          if (value?.[0] && value[1]) setDays([dayjs(value[0].toDate()), dayjs(value[1].toDate())]);
        }} />
      <Select allowClear value={category} placeholder={translate("Tất cả loại")} data-testid="audit-category"
        aria-label={translate("Loại hoạt động")} onChange={setCategory}
        options={auditCategories.map((key) => ({ value: key, label: translate(categoryLabels[key]) }))} />
      <Select allowClear showSearch optionFilterProp="label" value={actor} placeholder={translate("Mọi người")}
        data-testid="audit-actor" aria-label={translate("Người thực hiện")} loading={people.isLoading} onChange={setActor}
        options={people.data?.map((person) => ({ value: person.id, label: person.name }))} />
      <InputNumber min={1} precision={0} value={job} placeholder={translate("Mã job")} data-testid="audit-job"
        aria-label={translate("Lọc theo mã job")} onChange={(value) => setJob(value ?? undefined)} />
    </div>
    {logs.error && <Alert type="error" showIcon message={translate("Chưa tải được nhật ký hệ thống")}
      description={logs.error.message} />}
    {unavailable.has("cvat") && <Alert type="warning" showIcon data-testid="audit-cvat-unavailable"
      message={translate("Chưa đọc được nhật ký thao tác CVAT. Các nguồn khác vẫn hiển thị đầy đủ.")} />}
    {compact ? <ul className="audit-cards" data-testid="audit-cards">
      {rows.length ? rows.map((entry) => <li key={entry.key} data-testid={`audit-row-${entry.key}`}>
        <header><Action entry={entry} /><time dateTime={entry.at}>{moment(entry.at)}</time></header>
        <Actor entry={entry} />
        <Target entry={entry} />
        {detailSummary(entry) && <p>{detailSummary(entry)}</p>}
      </li>) : !logs.isLoading && empty}
    </ul> : <div className="partner-performance-table">
      <Table<AuditEntry> rowKey="key" size="small" dataSource={rows} loading={logs.isLoading} pagination={false}
        tableLayout="fixed" scroll={{ x: 960 }} locale={{ emptyText: empty }}
        onRow={(entry) => ({ "data-testid": `audit-row-${entry.key}` } as React.HTMLAttributes<HTMLElement>)}
        expandable={{ expandedRowRender: (entry) => <Detail entry={entry} /> }}
        columns={[
          {
            title: translate("Thời gian"),
            key: "at",
            width: 170,
            render: (_, entry) => <time dateTime={entry.at}>{moment(entry.at)}</time>,
          },
          {
            title: translate("Người thực hiện"), key: "actor", width: 190, render: (_, entry) => <Actor entry={entry} />,
          },
          {
            title: translate("Hành động"), key: "action", width: 250, render: (_, entry) => <Action entry={entry} />,
          },
          {
            title: translate("Đối tượng"), key: "target", width: 200, render: (_, entry) => <Target entry={entry} />,
          },
          {
            title: translate("Chi tiết"),
            key: "detail",
            render: (_, entry) => {
              const summary = detailSummary(entry);
              return summary ? <Tooltip title={summary}><span className="audit-summary">{summary}</span></Tooltip> : "—";
            },
          },
        ]} />
    </div>}
    {logs.hasNextPage && <div className="audit-more">
      <Button data-testid="audit-more" loading={logs.isFetchingNextPage} onClick={() => { void logs.fetchNextPage(); }}>
        {translate("Tải thêm")}</Button>
    </div>}
  </section>;
}
