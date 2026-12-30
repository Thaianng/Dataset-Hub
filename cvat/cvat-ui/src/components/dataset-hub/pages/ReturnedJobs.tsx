import { formatMessage, translate } from "i18n";
import { intlLocale } from "i18n/language";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Empty, Table, Tag, type TableColumnsType,
} from "antd";
import { getReturnedJobs, type ReturnedJob } from "../api/client";
import { acceptanceVia } from "./AcceptedJobs";
import { byJobId, jobSearchTerms, matchesJobSearch } from "./job-search";

const place = {
  annotation: "Đang gán lại",
  validation: "Chờ đối tác duyệt lại",
  acceptance: "Đã nộp lại, chờ nghiệm thu",
  completed: "Đã nghiệm thu",
} as const;
type Place = keyof typeof place;
const placeOf = (job: ReturnedJob): Place => (
  job.stage === "acceptance" && job.state === "completed" ? "completed" : job.stage as Place);
const color: Record<Place, string> = {
  annotation: "orange", validation: "gold", acceptance: "blue", completed: "green",
};
const SHOWN = 2;

function Notes({ job }: { job: ReturnedJob }): JSX.Element {
  const [open, setOpen] = useState(false);
  if (!job.notes.length) return <>—</>;
  return <>
    <ul className="acceptance-return-notes">
      {(open ? job.notes : job.notes.slice(0, SHOWN)).map((note) => <li key={`${note.frame}:${note.text}`}>
        {note.frame !== null && <a href={`/tasks/${job.task_id}/jobs/${job.id}?frame=${note.frame}`} target="_blank"
          rel="noopener noreferrer">{formatMessage("Ảnh {0}", [String(note.frame)])}</a>}
        <span>{note.text}</span>
      </li>)}
    </ul>
    {job.notes.length > SHOWN && <Button type="link" size="small" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? translate("Thu gọn") : formatMessage("Xem thêm {0} lỗi", [String(job.notes.length - SHOWN)])}</Button>}
  </>;
}

/** Jobs of one engagement sent back from acceptance at least once, with where each is now. */
export default function ReturnedJobs({ engagementId, search }: { engagementId: number; search: string }): JSX.Element {
  const query = useQuery({
    queryKey: ["acceptance-returned", engagementId],
    queryFn: ({ signal }) => getReturnedJobs(engagementId, signal),
  });
  const name = (id: number | null): string => (id === null ? "—" : query.data?.people[String(id)] ?? `#${id}`);
  const rows = useMemo(() => {
    const terms = jobSearchTerms(search);
    return (query.data?.jobs ?? []).filter((job) => matchesJobSearch(job.id, terms)).sort(byJobId);
  }, [query.data, search]);
  const working = rows.filter((job) => job.stage !== "acceptance").length;
  const columns: TableColumnsType<ReturnedJob> = [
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
    {
      title: translate("Hiện tại"),
      key: "place",
      filters: (Object.keys(place) as Place[]).map((value) => ({ value, text: translate(place[value]) })),
      onFilter: (value, job) => placeOf(job) === value,
      render: (_, job) => <Tag color={color[placeOf(job)]}>{translate(place[placeOf(job)])}</Tag>,
    },
    { title: translate("Người gán nhãn"), key: "annotator", render: (_, job) => name(job.annotator) },
    { title: translate("Người trả"), key: "returned_by", render: (_, job) => name(job.returned_by) },
    {
      title: translate("Trả lúc"),
      dataIndex: "returned_at",
      sorter: (left, right) => left.returned_at.localeCompare(right.returned_at),
      render: (value: string) => new Date(value).toLocaleString(intlLocale, { dateStyle: "short", timeStyle: "short" }),
    },
    {
      title: translate("Cách trả"),
      key: "via",
      render: (_, job) => <Tag>{translate(acceptanceVia[job.via])}</Tag>,
    },
    { title: translate("Lý do"), key: "notes", render: (_, job) => <Notes job={job} /> },
  ];

  return <div data-testid="acceptance-returned">
    {query.error && <Alert type="error" showIcon
      message={query.error instanceof Error ? query.error.message : String(query.error)} />}
    {query.data && <p className="acceptance-muted" role="status">
      {formatMessage("{0} job đã trả về · {1} job đối tác đang sửa",
        [rows.length.toLocaleString(intlLocale), working.toLocaleString(intlLocale)])}
    </p>}
    <Table<ReturnedJob> rowKey="id" size="small" dataSource={rows} columns={columns} loading={query.isLoading}
      scroll={{ x: "max-content" }} pagination={{ pageSize: 50, hideOnSinglePage: true, showSizeChanger: false }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Chưa có job nào bị trả về")} /> }} />
  </div>;
}
