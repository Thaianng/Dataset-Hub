import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Select, Table, Tag, Tooltip,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { Link } from "react-router-dom";
import { getEngagementActivity, type DatasetEngagement, type EngagementWorkTime } from "../api/client";
import { useCurrentUser } from "../api/useCurrentUser";

const stages: Record<EngagementWorkTime["stage"], string> = {
  annotation: translate("Gán nhãn"), validation: "Review", acceptance: "Nghiệm thu", unclassified: translate("Chưa phân loại"),
};

export function formatWorkingMinutes(value: number): string {
  return formatMessage("{0} phút", [(value / 60000).toLocaleString(intlLocale, { maximumFractionDigits: 1 })]);
}

export function WorkTimeTable({
  rows, total, page, setPage, loading, visibleJobs, timeZone,
}: {
  rows: EngagementWorkTime[]; total: number; page: number; setPage: (page: number) => void;
  loading: boolean; visibleJobs: ReadonlySet<number>; timeZone: string | null;
}): JSX.Element {
  return <Table<EngagementWorkTime> className="partner-jobs-table" data-testid="engagement-activity-table"
    rowKey={(row) => `${row.user_id}:${row.job_id}:${row.stage}`} size="small" loading={loading}
    onRow={(row) => ({ id: `work-time-${row.user_id}-${row.job_id}-${row.stage}` })}
    dataSource={rows} scroll={{ x: 650 }}
    pagination={{
      current: page, pageSize: 20, total, showSizeChanger: false, hideOnSinglePage: true, onChange: setPage,
    }}
    locale={{ emptyText: translate("Chưa có log hoạt động trong khoảng đã chọn") }} columns={[
      { title: translate("Người thực hiện"), dataIndex: "name" },
      {
        title: translate("Job"),
        render: (_: object, row) => (visibleJobs.has(row.job_id) ?
          <Link to={`/tasks/${row.task_id}/jobs/${row.job_id}`}>#{row.job_id}</Link> : `#${row.job_id}`),
      },
      { title: translate("Giai đoạn"), dataIndex: "stage", render: (stage: EngagementWorkTime["stage"]) => <Tag>{stages[stage]}</Tag> },
      {
        title: translate("Thời gian hoạt động"), dataIndex: "working_ms", align: "right", render: formatWorkingMinutes,
      },
      {
        title: translate("Ghi nhận gần nhất"),
        dataIndex: "last_seen",
        render: (value: string) => new Date(value).toLocaleString(intlLocale, timeZone ? { timeZone } : undefined),
      },
    ]} />;
}

export default function EngagementActivity({ item }: { item: DatasetEngagement }): JSX.Element {
  const [days, setDays] = useState(7);
  const [page, setPage] = useState(1);
  const user = useCurrentUser();
  const query = useQuery({
    queryKey: ["engagement-activity", user?.user_id, item.id, days, page],
    queryFn: ({ signal }) => getEngagementActivity(item.id, days, page, signal),
    staleTime: 30_000,
  });
  return <section data-testid={`engagement-activity-${item.id}`}>
    <header className="partner-jobs-heading"><h3>{translate("Nhật ký thời gian")}</h3><div className="partner-activity-actions">
      <Select data-testid="engagement-activity-days" aria-label={translate("Khoảng thời gian hoạt động")} value={days}
        options={[{ value: 1, label: translate("24 giờ qua") }, { value: 7, label: translate("7 ngày qua") }, { value: 30, label: translate("30 ngày qua") }]}
        onChange={(value: number) => { setDays(value); setPage(1); }} />
      <Tooltip title={translate("Làm mới")}><Button icon={<ReloadOutlined />} aria-label={translate("Làm mới nhật ký thời gian")}
        data-testid="engagement-activity-refresh" loading={query.isFetching} onClick={() => { void query.refetch(); }} /></Tooltip>
    </div></header>
    {query.error && <Alert type="error" showIcon message={translate("Chưa tải được nhật ký thời gian")} description={query.error.message} />}
    <WorkTimeTable rows={query.error ? [] : query.data?.items ?? []} total={query.data?.total ?? 0}
      page={page} setPage={setPage} loading={query.isFetching} timeZone={null}
      visibleJobs={new Set(item.closed ? [] : item.jobs.map((job) => job.id))} />
    <p className="partner-activity-note">{translate("Ước tính từ thao tác khi job có focus. Khoảng gián đoạn từ 100 giây được loại. Log gửi định kỳ khoảng 90 giây; log cũ chưa ghi giai đoạn sẽ hiện “Chưa phân loại”.")}</p>
  </section>;
}
