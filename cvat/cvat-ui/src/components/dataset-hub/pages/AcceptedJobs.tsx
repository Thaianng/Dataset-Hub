import { formatMessage, translate } from "i18n";
import { intlLocale } from "i18n/language";
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Empty, Table, Tag, Tooltip, type TableColumnsType,
} from "antd";
import { getAcceptedJobs, type AcceptedJob } from "../api/client";
import { byJobId, jobSearchTerms, matchesJobSearch } from "./job-search";

export const acceptanceVia = {
  sample: "Mẫu kiểm tra",
  mcp: "Claude (MCP)",
  cvat: "Trên CVAT",
} as const satisfies Record<AcceptedJob["via"], string>;

/** Jobs of one engagement already accepted, loaded only when this list is opened. */
export default function AcceptedJobs({ engagementId, search }: { engagementId: number; search: string }): JSX.Element {
  const query = useQuery({
    queryKey: ["acceptance-accepted", engagementId],
    queryFn: ({ signal }) => getAcceptedJobs(engagementId, signal),
  });
  const name = (id: number | null): string => (id === null ? "—" : query.data?.people[String(id)] ?? `#${id}`);
  const rows = useMemo(() => {
    const terms = jobSearchTerms(search);
    return (query.data?.jobs ?? []).filter((job) => matchesJobSearch(job.id, terms)).sort(byJobId);
  }, [query.data, search]);
  const images = rows.reduce((total, job) => total + job.images, 0);
  const columns: TableColumnsType<AcceptedJob> = [
    {
      title: translate("Job"),
      key: "job",
      render: (_, job) => <a href={`/tasks/${job.task_id}/jobs/${job.id}`} target="_blank"
        rel="noopener noreferrer">{`#${job.id}`}</a>,
      sorter: byJobId,
      defaultSortOrder: "ascend",
      sortDirections: ["ascend", "descend", "ascend"],
    },
    {
      title: translate("Ảnh"),
      dataIndex: "images",
      align: "right",
      render: (value: number) => value.toLocaleString(intlLocale),
      sorter: (left, right) => left.images - right.images,
    },
    { title: translate("Người gán nhãn"), key: "annotator", render: (_, job) => name(job.annotator) },
    { title: translate("Người kiểm duyệt"), key: "validator", render: (_, job) => name(job.validator) },
    { title: translate("Người nghiệm thu"), key: "accepted_by", render: (_, job) => name(job.accepted_by) },
    {
      title: translate("Nghiệm thu lúc"),
      dataIndex: "accepted_at",
      sorter: (left, right) => left.accepted_at.localeCompare(right.accepted_at),
      render: (value: string) => new Date(value).toLocaleString(intlLocale, { dateStyle: "short", timeStyle: "short" }),
    },
    {
      title: translate("Cách nghiệm thu"),
      key: "via",
      render: (_, job) => <Tag>{translate(acceptanceVia[job.via])}</Tag>,
    },
    {
      title: translate("Đã xem"),
      key: "viewed",
      align: "right",
      render: (_, job) => (job.viewed === null ? "—" : <Tooltip title={translate("Số ảnh đã mở qua MCP trước khi nghiệm thu")}>
        <Tag color={job.viewed === 0 ? "red" : undefined}>{`${job.viewed}/${job.images}`}</Tag>
      </Tooltip>),
      sorter: (left, right) => (left.viewed ?? Infinity) - (right.viewed ?? Infinity),
    },
    {
      title: translate("Ghi chú"),
      dataIndex: "note",
      ellipsis: { showTitle: false },
      render: (value: string) => (value ? <Tooltip title={value}><span>{value}</span></Tooltip> : "—"),
    },
  ];

  return <div className="acceptance-accepted" data-testid="acceptance-accepted">
    {query.error && <Alert type="error" showIcon message={query.error instanceof Error ? query.error.message : String(query.error)} />}
    {query.data && <p className="acceptance-muted" role="status">
      {formatMessage("{0} job · {1} ảnh đã nghiệm thu", [rows.length.toLocaleString(intlLocale), images.toLocaleString(intlLocale)])}
    </p>}
    <Table<AcceptedJob> rowKey="id" size="small" dataSource={rows} columns={columns} loading={query.isLoading}
      scroll={{ x: "max-content" }} pagination={{ pageSize: 50, hideOnSinglePage: true, showSizeChanger: false }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Chưa có job nào được nghiệm thu")} /> }} />
  </div>;
}
