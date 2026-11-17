import { useState } from "react";
import {
  Alert, Button, Collapse, Form, InputNumber, Modal, Select, Space, Table, Tabs, Tag,
} from "antd";
import { Link } from "react-router-dom";
import {
  closeEngagement,
  saveEngagementQuota, savePartnerPersonQuota, assignEngagementJob, type DatasetEngagement, type EngagementJob,
} from "../api/client";
import { PartnerAnnotatorStatistics, PartnerImageOverview } from "./PartnerImageStatistics";
import EngagementActivity from "./EngagementActivity";

type EngagementProps = { item: DatasetEngagement; refresh: () => Promise<void>; admin: boolean; canManage: boolean };

export default function Engagement({
  item, refresh, admin, canManage,
}: EngagementProps): JSX.Element {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("all");
  async function perform(action: () => Promise<object>): Promise<void> {
    setBusy(true); setError(null);
    try { await action(); await refresh(); } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  const rows = item.jobs.filter((job) => filter === "all" || job.stage === filter);
  return <div className="partner-engagement-work" data-testid={`engagement-work-${item.id}`}>
    {(admin || canManage) && <PartnerImageOverview items={[item]} />}
    {item.provision && <Alert showIcon
      type={item.provision.state === "failed" ? "error" : item.provision.state === "queued" ? "info" : "success"}
      message={item.provision.state === "failed" ? "Tạo job đã dừng" : item.provision.state === "queued" ? "Đang tạo job" : "Đã tạo xong job"}
      description={item.provision.error} />}
    {item.release_error && <Alert type="error" showIcon message="Chưa phát hành được phiên bản" description={item.release_error} />}
    {item.released_version ? <Tag color="green">Phiên bản: {item.released_version}</Tag> :
      item.jobs.length > 0 && item.jobs.every((job) => job.stage === "acceptance" && job.state === "completed") &&
        <Tag color="processing">Đã nghiệm thu · đang tạo phiên bản</Tag>}
    {error && <Alert type="error" message={error} showIcon />}
    {admin && !item.closed && <Button className="partner-close-engagement" data-testid={`engagement-close-${item.id}`} disabled={busy || !item.released_version} onClick={() => Modal.confirm({
      title: "Kết thúc đợt giao dataset?",
      content: "Các job phải được nghiệm thu trước khi đóng đợt giao. Lịch sử được giữ lại.",
      onOk: () => perform(() => closeEngagement(item.id)),
    })}>Kết thúc đợt giao</Button>}
    {!admin && canManage && <Form className="partner-quota-form" layout="inline" initialValues={{ jobs: item.max_active_jobs, rejects: item.max_rejections }}
      disabled={busy || item.closed} onFinish={(values: { jobs: number; rejects: number }) => {
        void perform(() => saveEngagementQuota(item.id, values.jobs, values.rejects));
      }}>
      <Form.Item name="jobs" label="Job/người" rules={[{ required: true }]}><InputNumber min={1} max={1000} /></Form.Item>
      <Form.Item name="rejects" label="Ngưỡng trả sửa" rules={[{ required: true }]}><InputNumber min={1} max={100} /></Form.Item>
      <Button htmlType="submit" data-testid={`engagement-quota-${item.id}`} loading={busy}>Lưu quota</Button>
    </Form>}
    {!admin && canManage && <Collapse items={[{
      key: "team",
      label: `Đội ngũ & quota · ${item.members.length} người`,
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
          <Form.Item><strong>{member.name}</strong>{member.reviewer && <Tag>Reviewer</Tag>}</Form.Item>
          <Form.Item name="jobs" label="Job" rules={[{ required: true }]}><InputNumber min={1} max={1000} /></Form.Item>
          <Form.Item name="rejects" label="Lượt trả sửa" rules={[{ required: true }]}><InputNumber min={1} max={100} /></Form.Item>
          <Button htmlType="submit" data-testid={`person-quota-${member.id}`}>Lưu</Button>
        </Form>;
      })}</Space>,
    }]} />}
    <Tabs className="partner-work-tabs" data-testid={`engagement-tabs-${item.id}`} items={[{
      key: "jobs",
      label: `Công việc (${item.jobs.length})`,
      children: <>
        <div className="partner-jobs-heading"><h3>Công việc</h3><Select aria-label="Trạng thái công việc" value={filter} onChange={setFilter} style={{ width: 220 }} options={[
          { value: "validation", label: "Chờ review" }, { value: "annotation", label: "Gán nhãn / cần sửa" },
          { value: "acceptance", label: "Nghiệm thu" }, { value: "all", label: "Tất cả" },
        ]} /></div>
        <Table className="partner-jobs-table" rowKey="id" size="small" dataSource={rows} pagination={{ pageSize: 10 }} scroll={{ x: 700 }} columns={[
          { title: "Job", dataIndex: "id", render: (id: number, job: EngagementJob) => <Link to={`/tasks/${job.task_id}/jobs/${id}`}>#{id}</Link> },
          { title: "Ảnh", dataIndex: "images" }, { title: "Đã gán", dataIndex: "worked" }, { title: "Đã duyệt", dataIndex: "accepted" }, { title: "Cần sửa", dataIndex: "rejected" },
          { title: "Không nhãn", dataIndex: "unlabeled", render: (count: number | null) => (count === null ? "—" : count.toLocaleString("vi-VN")) },
          {
            title: "Trạng thái",
            render: (_: string, job: EngagementJob) => <Tag>{job.state === "completed" ? "Hoàn thành" :
              job.state === "rejected" ? job.assignee_id ? "Cần sửa" : "Chờ chuyển người" :
                job.stage === "validation" ? "Chờ review" : job.stage === "acceptance" ? "Chờ nghiệm thu" : "Gán nhãn"}</Tag>,
          },
          {
            title: "Annotator",
            render: (_: string, job: EngagementJob) => <Select style={{ width: 200 }} value={job.assignee_id}
              placeholder="Chọn người nhận" disabled={!canManage || busy || item.closed || (job.stage !== "annotation" && job.assignee_id !== null)}
              data-testid={`engagement-assignee-${job.id}`} options={item.members.map((member) => ({ value: member.id, label: member.name }))}
              onChange={(id: number) => { void perform(() => assignEngagementJob(item.id, job.id, id)); }} />,
          },
        ]} />
      </>,
    }, ...((admin || canManage) ? [{
      key: "performance",
      label: <span data-testid={`engagement-performance-tab-${item.id}`}>Hiệu suất</span>,
      children: <PartnerAnnotatorStatistics partnerName={item.partner_name}
        items={[item]} members={item.members} renderActions={null} />,
    }, {
      key: "activity", label: "Thời gian", children: <EngagementActivity item={item} />,
    }] : [])]} />
  </div>;
}
