import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import {
  Alert, Button, Collapse, Form, InputNumber, Modal, Select, Space, Table, Tabs, Tag,
} from "antd";
import { Link } from "react-router-dom";
import {
  bindPartnerGroup, closeEngagement,
  saveEngagementQuota, savePartnerPersonQuota, assignEngagementJob, type DatasetEngagement, type EngagementJob,
} from "../api/client";
import { PartnerAnnotatorStatistics, PartnerImageOverview } from "./PartnerImageStatistics";
import RedistributeJobsDialog from "./RedistributeJobsDialog";
import EngagementActivity from "./EngagementActivity";

type EngagementProps = { item: DatasetEngagement; refresh: () => Promise<void>; admin: boolean; canManage: boolean };

export default function Engagement({
  item, refresh, admin, canManage,
}: EngagementProps): JSX.Element {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [redistribute, setRedistribute] = useState(false);
  const [selection, setSelection] = useState<React.Key[]>([]);
  const [groupId, setGroupId] = useState<number | null>(null);
  const [groupFilter, setGroupFilter] = useState<number | "all" | "none">("all");
  const [filter, setFilter] = useState("all");
  async function perform(action: () => Promise<object>): Promise<void> {
    setBusy(true); setError(null);
    try { await action(); await refresh(); } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  const { groups } = item;
  const rows = item.jobs.filter((job) => (filter === "all" || job.stage === filter) &&
    (groupFilter === "all" || (groupFilter === "none" ? job.group_id === null : job.group_id === groupFilter)));
  return <div className="partner-engagement-work" data-testid={`engagement-work-${item.id}`}>
    {(admin || canManage) && <PartnerImageOverview items={[item]} />}
    {item.provision && <Alert showIcon
      type={item.provision.state === "failed" ? "error" : item.provision.state === "queued" ? "info" : "success"}
      message={item.provision.state === "failed" ? translate("Tạo job đã dừng") : item.provision.state === "queued" ? translate("Đang tạo job") : translate("Đã tạo xong job")}
      description={item.provision.error} />}
    {item.release_error && <Alert type="error" showIcon message={translate("Chưa phát hành được phiên bản")} description={item.release_error} />}
    {item.released_version ? <Tag color="green">{`${translate("Phiên bản:")} `}{item.released_version}</Tag> :
      item.jobs.length > 0 && item.jobs.every((job) => job.stage === "acceptance" && job.state === "completed") &&
        <Tag color="processing">{translate("Đã nghiệm thu · đang tạo phiên bản")}</Tag>}
    {error && <Alert type="error" message={error} showIcon />}
    {admin && !item.closed && <Button className="partner-close-engagement" data-testid={`engagement-close-${item.id}`} disabled={busy || !item.released_version} onClick={() => Modal.confirm({
      title: translate("Kết thúc đợt giao dataset?"),
      content: translate("Các job phải được nghiệm thu trước khi đóng đợt giao. Lịch sử được giữ lại."),
      onOk: () => perform(() => closeEngagement(item.id)),
    })}>{translate("Kết thúc đợt giao")}</Button>}
    {!admin && canManage && item.can_manage_quota && <Form className="partner-quota-form" layout="inline" initialValues={{ jobs: item.max_active_jobs, rejects: item.max_rejections }}
      disabled={busy || item.closed} onFinish={(values: { jobs: number; rejects: number }) => {
        void perform(() => saveEngagementQuota(item.id, values.jobs, values.rejects));
      }}>
      <Form.Item name="jobs" label={translate("Job/người")} rules={[{ required: true }]}><InputNumber min={1} max={1000} /></Form.Item>
      <Form.Item name="rejects" label={translate("Ngưỡng trả sửa")} rules={[{ required: true }]}><InputNumber min={1} max={100} /></Form.Item>
      <Button htmlType="submit" data-testid={`engagement-quota-${item.id}`} loading={busy}>{translate("Lưu quota")}</Button>
    </Form>}
    {!admin && canManage && <Collapse items={[{
      key: "team",
      label: formatMessage("Đội ngũ & quota · {0} người", [String(item.members.length)]),
      children:
      <Space direction="vertical" style={{ width: "100%" }}>{item.members.map((member) => {
        const quota = item.quotas.find((entry) => entry.user_id === member.id);
        return <Form key={member.id} layout="inline" disabled={busy || item.closed}
          initialValues={{
            jobs: quota?.max_active_jobs ?? item.max_active_jobs,
            rejects: quota?.max_rejections ?? item.max_rejections,
          }}
          onFinish={(values: { jobs: number; rejects: number }) => {
            void perform(() => savePartnerPersonQuota(item.id, member.id, values.jobs, values.rejects));
          }}>
          <Form.Item><strong>{member.name}</strong>{member.reviewer && <Tag>{translate("Reviewer")}</Tag>}</Form.Item>
          <Form.Item name="jobs" label={translate("Job")} rules={[{ required: true }]}><InputNumber min={1} max={1000} /></Form.Item>
          <Form.Item name="rejects" label={translate("Lượt trả sửa")} rules={[{ required: true }]}><InputNumber min={1} max={100} /></Form.Item>
          <Button htmlType="submit" data-testid={`person-quota-${member.id}`}>{translate("Lưu")}</Button>
        </Form>;
      })}</Space>,
    }]} />}
    {redistribute && <RedistributeJobsDialog item={item} onClose={() => setRedistribute(false)} refresh={refresh} />}
    <Tabs className="partner-work-tabs" data-testid={`engagement-tabs-${item.id}`} items={[{
      key: "jobs",
      label: formatMessage("Công việc ({0})", [String(item.jobs.length)]),
      children: <>
        <div className="partner-jobs-heading"><h3>{translate("Công việc")}</h3><Select aria-label={translate("Trạng thái công việc")} value={filter} onChange={setFilter} style={{ width: 220 }} options={[
          { value: "validation", label: translate("Chờ review") }, { value: "annotation", label: translate("Gán nhãn / cần sửa") },
          { value: "acceptance", label: translate("Nghiệm thu") }, { value: "all", label: translate("Tất cả") },
        ]} /></div>
        {canManage && !item.closed && !item.released_version && <div className="partner-allocation-toolbar">
          <Select aria-label={translate("Lọc nhóm làm việc")} data-testid="engagement-group-filter" value={groupFilter} onChange={setGroupFilter}
            options={[{ value: "all", label: translate("Tất cả nhóm") }, { value: "none", label: translate("Chưa có nhóm") }, ...groups.map((group) => ({ value: group.id, label: group.name }))]} />
          <span className="partner-allocation-selected">{selection.length ? formatMessage("{0} job đã chọn", [String(selection.length)]) : translate("Chọn job để giao nhóm")}</span>
          <Select aria-label={translate("Nhóm nhận công việc")} data-testid="engagement-bind-group" placeholder={translate("Nhóm phụ trách")} value={groupId} onChange={setGroupId}
            options={groups.map((group) => ({ value: group.id, label: group.name }))} />
          <Button disabled={!selection.length || groupId === null || busy} data-testid="engagement-bind-submit"
            onClick={() => {
              if (groupId !== null) void perform(() => bindPartnerGroup(item.id, groupId, selection.map(Number)));
            }}>{translate("Giao nhóm")}</Button>
          <Button type="primary" data-testid="engagement-redistribute" onClick={() => setRedistribute(true)}>{translate("Chia lại ảnh")}</Button>
        </div>}
        <Table rowSelection={canManage && !item.closed && !item.released_version ? {
          selectedRowKeys: selection,
          onChange: setSelection,
          getCheckboxProps: (job: EngagementJob) => ({
            disabled: job.stage !== "annotation", "data-testid": `engagement-job-select-${job.id}`,
          }),
        } : undefined} className="partner-jobs-table" rowKey="id" size="small" dataSource={rows} pagination={{ pageSize: 10 }} scroll={{ x: 700 }} columns={[
          { title: translate("Job"), dataIndex: "id", render: (id: number, job: EngagementJob) => <Link to={`/tasks/${job.task_id}/jobs/${id}`}>#{id}</Link> },
          { title: translate("Nhóm"), dataIndex: "group_id", render: (id: number | null) => groups.find((group) => group.id === id)?.name ?? "—" },
          { title: translate("Ảnh"), dataIndex: "images" }, { title: translate("Đã gán"), dataIndex: "worked" }, { title: translate("Đã duyệt"), dataIndex: "accepted" }, { title: translate("Cần sửa"), dataIndex: "rejected" },
          { title: translate("Không nhãn"), dataIndex: "unlabeled", render: (count: number | null) => (count === null ? "—" : count.toLocaleString(intlLocale)) },
          {
            title: translate("Trạng thái"),
            render: (_: string, job: EngagementJob) => <Tag>{job.state === "completed" ? "Hoàn thành" :
              job.state === "rejected" ? job.assignee_id ? "Cần sửa" : translate("Chờ chuyển người") :
                job.stage === "validation" ? "Chờ review" : job.stage === "acceptance" ? "Chờ nghiệm thu" : translate("Gán nhãn")}</Tag>,
          },
          {
            title: translate("Annotator"),
            render: (_: string, job: EngagementJob) => <Select style={{ width: 200 }} value={job.assignee_id}
              placeholder={translate("Chọn người nhận")} disabled={!canManage || busy || item.closed || (job.stage !== "annotation" && job.assignee_id !== null)}
              data-testid={`engagement-assignee-${job.id}`} options={item.members.map((member) => ({ value: member.id, label: member.name }))}
              onChange={(id: number) => { void perform(() => assignEngagementJob(item.id, job.id, id)); }} />,
          },
        ]} />
      </>,
    }, ...((admin || canManage) ? [{
      key: "performance",
      label: <span data-testid={`engagement-performance-tab-${item.id}`}>{translate("Hiệu suất")}</span>,
      children: <PartnerAnnotatorStatistics partnerName={item.partner_name}
        items={[item]} members={item.members} renderActions={null} />,
    }, {
      key: "activity", label: translate("Thời gian"), children: <EngagementActivity item={item} />,
    }] : [])]} />
  </div>;
}
