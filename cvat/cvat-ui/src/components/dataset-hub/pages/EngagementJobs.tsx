import { formatMessage, translate } from "i18n";
import { intlLocale } from "i18n/language";
import { useState, type Key } from "react";
import {
  Button, Empty, Grid, Input, Select, Table, type TableColumnsType,
} from "antd";
import { AppstoreAddOutlined, ArrowRightOutlined, RetweetOutlined } from "@ant-design/icons";
import { Link } from "react-router-dom";
import {
  assignEngagementJob, bindPartnerGroup, type DatasetEngagement, type EngagementJob,
} from "../api/client";
import { JobStatus } from "./PartnerStatus";
import GroupJobBoard from "./GroupJobBoard";
import { jobStep, stepName, type JobStep } from "./job-steps";
import { byJobId, jobSearchTerms, matchesJobSearch } from "./job-search";

type Props = {
  item: DatasetEngagement;
  canManage: boolean;
  busy: boolean;
  perform: (action: () => Promise<object>) => Promise<void>;
  openRedistribution: () => void;
};

const jobCounts = [
  ["images", "Ảnh"], ["worked", "Đã gán"], ["accepted", "Đối tác đã duyệt"],
  ["rejected", "Cần sửa"], ["unlabeled", "Không nhãn"],
] as const;

export default function EngagementJobs({
  item, canManage, busy, perform, openRedistribution,
}: Props): JSX.Element {
  const compact = Grid.useBreakpoint().md === false;
  const [selection, setSelection] = useState<Key[]>([]);
  const [groupId, setGroupId] = useState<number | null>(null);
  const [groupFilter, setGroupFilter] = useState<number | "all" | "none">("all");
  const [filter, setFilter] = useState<JobStep | "all">("all");
  const [assigneeFilter, setAssigneeFilter] = useState<number | "all" | "none">("all");
  const [search, setSearch] = useState("");
  const terms = jobSearchTerms(search);
  const [board, setBoard] = useState(false);
  const canAllocate = canManage && !item.closed && !item.released_version;
  const groups = item.groups.map((group) => ({ value: group.id, label: group.name }));
  const groupJobs = item.jobs.filter((job) => groupFilter === "all" ||
    (groupFilter === "none" ? job.group_id === null : job.group_id === groupFilter));
  const groupRows = groupJobs.filter((job) => (assigneeFilter === "all" ||
    (assigneeFilter === "none" ? job.assignee_id === null : job.assignee_id === assigneeFilter)) &&
    matchesJobSearch(job.id, terms));
  const assigned = (id: number | null): number => groupJobs.filter((job) => job.assignee_id === id).length;
  const assignees = [
    { value: "all" as const, label: `${translate("Tất cả người gán")} (${groupJobs.length})` },
    { value: "none" as const, label: `${translate("Chưa giao")} (${assigned(null)})` },
    ...item.members.filter((member) => item.jobs.some((job) => job.assignee_id === member.id))
      .sort((left, right) => left.name.localeCompare(right.name))
      .map((member) => ({ value: member.id, label: `${member.name} (${assigned(member.id)})` })),
  ];
  const rows = groupRows.filter((job) => filter === "all" || jobStep(job) === filter).sort(byJobId);
  const steps = (["all", "annotating", "rework", "review", "acceptance", "accepted"] as const).map((step) => {
    const found = step === "all" ? groupRows : groupRows.filter((job) => jobStep(job) === step);
    return {
      step,
      label: step === "all" ? translate("Tất cả") : stepName(step, true),
      jobs: found.length,
      images: found.reduce((sum, job) => sum + job.images, 0),
    };
  });
  const visibleSelection = selection.filter((id) => rows.some((job) => job.id === id && job.stage === "annotation"));
  const people = item.members.map((member) => ({ value: member.id, label: member.name }));

  function assign(job: EngagementJob): JSX.Element {
    return <Select className="partner-assignee" aria-label={formatMessage("Người phụ trách job #{0}", [String(job.id)])}
      value={job.assignee_id} placeholder={translate("Chọn người nhận")} disabled={!canManage || busy || item.closed ||
        (job.stage !== "annotation" && job.assignee_id !== null)}
      showSearch optionFilterProp="label" data-testid={`engagement-assignee-${job.id}`} options={people}
      onChange={(id: number) => { void perform(() => assignEngagementJob(item.id, job.id, id)); }} />;
  }
  function identity(job: EngagementJob): JSX.Element {
    const group = groups.find((entry) => entry.value === job.group_id);
    return <div className="partner-job-identity">
      <Link to={`/tasks/${job.task_id}/jobs/${job.id}`} data-testid={`engagement-job-link-${job.id}`}>
        #{job.id}<ArrowRightOutlined aria-hidden="true" />
      </Link>
      {group && <small title={group.label}>{group.label}</small>}
    </div>;
  }
  function count(job: EngagementJob, field: typeof jobCounts[number][0]): JSX.Element {
    return <span className="partner-job-count" data-kind={field} data-empty={!job[field]}>
      {job[field]?.toLocaleString(intlLocale) ?? "—"}
    </span>;
  }

  const columns: TableColumnsType<EngagementJob> = compact ? [{
    title: translate("Job"),
    key: "compact",
    render: (_, job) => <div className="partner-job-compact">
      <div className="partner-job-compact-heading">{identity(job)}<JobStatus job={job} /></div>
      <dl>{jobCounts.map(([key, label]) => <div key={key}>
        <dt>{translate(label)}</dt><dd>{count(job, key)}</dd>
      </div>)}</dl>
      {assign(job)}
    </div>,
  }] : [
    {
      title: translate("Job"),
      key: "job",
      width: 140,
      render: (_, job) => identity(job),
      sorter: byJobId,
      defaultSortOrder: "ascend",
      sortDirections: ["ascend", "descend", "ascend"],
    },
    ...jobCounts.map(([key, label]) => ({
      title: translate(label),
      key,
      align: "right" as const,
      render: (_: string, job: EngagementJob) => count(job, key),
      sorter: (left: EngagementJob, right: EngagementJob) => (left[key] ?? -1) - (right[key] ?? -1),
    })),
    { title: translate("Trạng thái"), key: "status", render: (_, job) => <JobStatus job={job} /> },
    {
      title: translate("Annotator"), key: "assignee", width: 184, render: (_, job) => assign(job),
    },
  ];

  return <section className="partner-jobs">
    {item.jobs.length > 0 && <div className="partner-job-steps" role="group" aria-label={translate("Lọc job theo bước")}>
      {steps.map(({
        step, label, jobs, images,
      }) => <button key={step} type="button" aria-pressed={filter === step} data-testid={`engagement-step-${step}`}
        onClick={() => { setFilter(step); setSelection([]); }}>
        <span>{label}</span>
        <strong>{jobs.toLocaleString(intlLocale)}</strong>
        <small>{formatMessage("{0} ảnh", [images.toLocaleString(intlLocale)])}</small>
      </button>)}
    </div>}
    <div className="partner-job-toolbar">
      <div className="partner-job-filters">
        <div className="partner-filter-field">
          <label htmlFor={`engagement-job-search-${item.id}`}>{translate("Tìm job")}</label>
          <Input id={`engagement-job-search-${item.id}`} data-testid="engagement-job-search" allowClear
            inputMode="numeric" placeholder={translate("Mã job, vd 1493, 1443")} value={search}
            onChange={(event) => { setSearch(event.target.value); setSelection([]); }} />
        </div>
        {groups.length > 0 && <div className="partner-filter-field">
          <label htmlFor={`engagement-group-${item.id}`}>{translate("Nhóm")}</label>
          <Select id={`engagement-group-${item.id}`} data-testid="engagement-group-filter" value={groupFilter}
            onChange={(value) => { setGroupFilter(value); setSelection([]); }} options={[
              { value: "all", label: translate("Tất cả nhóm") }, { value: "none", label: translate("Chưa có nhóm") }, ...groups,
            ]} />
        </div>}
        <div className="partner-filter-field">
          <label htmlFor={`engagement-assignee-${item.id}`}>{translate("Người gán")}</label>
          <Select id={`engagement-assignee-${item.id}`} data-testid="engagement-assignee-filter" value={assigneeFilter}
            showSearch optionFilterProp="label" popupMatchSelectWidth={false} style={{ minWidth: 200 }}
            onChange={(value) => { setAssigneeFilter(value); setSelection([]); }} options={assignees} />
        </div>
      </div>
      {canAllocate && item.jobs.length > 0 && <div className="partner-job-actions">
        {groups.length > 0 && <Button icon={<AppstoreAddOutlined />} data-testid="engagement-group-board"
          onClick={() => setBoard(true)}>{translate("Phân job cho nhóm")}</Button>}
        <Button icon={<RetweetOutlined />} data-testid="engagement-redistribute"
          onClick={openRedistribution}>{translate("Chia lại ảnh")}</Button>
      </div>}
    </div>
    {canAllocate && groups.length > 0 && <GroupJobBoard key={board ? "open" : "closed"} item={item} open={board}
      onClose={() => setBoard(false)} perform={perform} />}

    {canAllocate && visibleSelection.length > 0 && <div className="partner-allocation-toolbar">
      <span className="partner-allocation-selected" role="status">
        {formatMessage("{0} job đã chọn", [String(visibleSelection.length)])}
      </span>
      <Select aria-label={translate("Nhóm nhận công việc")} data-testid="engagement-bind-group"
        placeholder={translate("Nhóm phụ trách")} value={groupId} onChange={setGroupId} options={groups} />
      <Button type="primary" disabled={groupId === null || busy} data-testid="engagement-bind-submit" onClick={() => {
        if (groupId === null) return;
        void perform(async () => {
          const result = await bindPartnerGroup(item.id, groupId, visibleSelection.map(Number));
          setSelection([]);
          return result;
        });
      }}>{translate("Giao nhóm")}</Button>
    </div>}

    <Table<EngagementJob> className={`partner-jobs-table${compact ? " partner-jobs-table-compact" : ""}`}
      rowKey="id" size="small" dataSource={rows} columns={columns} scroll={compact ? undefined : { x: 740 }}
      pagination={{ pageSize: 10, hideOnSinglePage: true, showSizeChanger: false }}
      locale={{
        emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={translate(item.jobs.length ? "Không có job phù hợp" : "Chưa có job")} />,
      }}
      rowSelection={canAllocate && groups.length > 0 ? {
        selectedRowKeys: visibleSelection,
        onChange: setSelection,
        getCheckboxProps: (job) => ({
          disabled: job.stage !== "annotation",
          "aria-label": formatMessage("Chọn job #{0}", [String(job.id)]),
          "data-testid": `engagement-job-select-${job.id}`,
        }),
      } : undefined} />
  </section>;
}
