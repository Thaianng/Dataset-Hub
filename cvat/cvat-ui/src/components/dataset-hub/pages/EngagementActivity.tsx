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
  annotation: "Gán nhãn", validation: "Review", acceptance: "Nghiệm thu", unclassified: "Chưa phân loại",
};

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
    <header className="partner-jobs-heading"><h3>Nhật ký thời gian</h3><div className="partner-activity-actions">
      <Select data-testid="engagement-activity-days" aria-label="Khoảng thời gian hoạt động" value={days}
        options={[{ value: 1, label: "24 giờ qua" }, { value: 7, label: "7 ngày qua" }, { value: 30, label: "30 ngày qua" }]}
        onChange={(value: number) => { setDays(value); setPage(1); }} />
      <Tooltip title="Làm mới"><Button icon={<ReloadOutlined />} aria-label="Làm mới nhật ký thời gian"
        data-testid="engagement-activity-refresh" loading={query.isFetching} onClick={() => { void query.refetch(); }} /></Tooltip>
    </div></header>
    {query.error && <Alert type="error" showIcon message="Chưa tải được nhật ký thời gian" description={query.error.message} />}
    <Table<EngagementWorkTime> className="partner-jobs-table" data-testid="engagement-activity-table"
      rowKey={(row) => `${row.user_id}:${row.job_id}:${row.stage}`} size="small" loading={query.isFetching}
      onRow={(row) => ({ id: `work-time-${row.user_id}-${row.job_id}-${row.stage}` })}
      dataSource={query.error ? [] : query.data?.items} scroll={{ x: 650 }}
      pagination={{
        current: page, pageSize: 20, total: query.data?.total ?? 0, showSizeChanger: false, onChange: setPage,
      }}
      locale={{ emptyText: "Chưa có log hoạt động trong khoảng đã chọn" }} columns={[
        { title: "Người thực hiện", dataIndex: "name" },
        {
          title: "Job",
          render: (_: object, row) => (item.closed ? `#${row.job_id}` :
            <Link to={`/tasks/${row.task_id}/jobs/${row.job_id}`}>#{row.job_id}</Link>),
        },
        { title: "Giai đoạn", dataIndex: "stage", render: (stage: EngagementWorkTime["stage"]) => <Tag>{stages[stage]}</Tag> },
        {
          title: "Thời gian hoạt động",
          dataIndex: "working_ms",
          align: "right",
          render: (value: number) => `${(value / 60000).toLocaleString("vi-VN", { maximumFractionDigits: 1 })} phút`,
        },
        { title: "Ghi nhận gần nhất", dataIndex: "last_seen", render: (value: string) => new Date(value).toLocaleString("vi-VN") },
      ]} />
    <p className="partner-activity-note">Ước tính từ thao tác khi job có focus. Khoảng gián đoạn từ 100 giây được loại.
      Log gửi định kỳ khoảng 90 giây; log cũ chưa ghi giai đoạn sẽ hiện “Chưa phân loại”.</p>
  </section>;
}
