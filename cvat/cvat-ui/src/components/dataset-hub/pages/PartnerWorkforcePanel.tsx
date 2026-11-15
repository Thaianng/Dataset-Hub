import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Collapse, Form, Input, InputNumber, Modal, Select, Space, Table, Tag,
} from "antd";
import { Link } from "react-router-dom";
import {
  getEngagements, getAnnotationPartners, createAnnotationPartner, createEngagement, closeEngagement,
  saveEngagementQuota, savePartnerPersonQuota, assignEngagementJob, type DatasetEngagement, type EngagementJob,
} from "../api/client";

type EngagementProps = { item: DatasetEngagement; refresh: () => Promise<void>; admin: boolean };

function Engagement({ item, refresh, admin }: EngagementProps): JSX.Element {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("validation");
  async function perform(action: () => Promise<object>): Promise<void> {
    setBusy(true); setError(null);
    try { await action(); await refresh(); } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  const rows = item.jobs.filter((job) => filter === "all" || job.stage === filter);
  return <Space direction="vertical" size={16} style={{ width: "100%" }}>
    {item.release_error && <Alert type="error" showIcon message="Chưa phát hành được phiên bản" description={item.release_error} />}
    {item.released_version ? <Tag color="green">Phiên bản: {item.released_version}</Tag> :
      item.jobs.length > 0 && item.jobs.every((job) => job.stage === "acceptance" && job.state === "completed") &&
        <Tag color="processing">Đã nghiệm thu · đang tạo phiên bản</Tag>}
    {error && <Alert type="error" message={error} showIcon />}
    {admin && !item.closed && <Button data-testid={`engagement-close-${item.id}`} disabled={busy || !item.released_version} onClick={() => Modal.confirm({
      title: "Kết thúc đợt giao dataset?",
      content: "Các job phải được nghiệm thu trước khi đóng đợt giao. Lịch sử được giữ lại.",
      onOk: () => perform(() => closeEngagement(item.id)),
    })}>Kết thúc đợt giao</Button>}
    {!admin && <Form layout="inline" initialValues={{ jobs: item.max_active_jobs, rejects: item.max_rejections }}
      disabled={busy || item.closed} onFinish={(values: { jobs: number; rejects: number }) => {
        void perform(() => saveEngagementQuota(item.id, values.jobs, values.rejects));
      }}>
      <Form.Item name="jobs" label="Job/người" rules={[{ required: true }]}><InputNumber min={1} max={1000} /></Form.Item>
      <Form.Item name="rejects" label="Ngưỡng trả sửa" rules={[{ required: true }]}><InputNumber min={1} max={100} /></Form.Item>
      <Button htmlType="submit" data-testid={`engagement-quota-${item.id}`} loading={busy}>Lưu quota</Button>
    </Form>}
    {!admin && <Collapse items={[{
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
    {admin && <Table rowKey="id" size="small" pagination={false} scroll={{ x: 500 }}
      dataSource={item.members} columns={[{ title: "Annotator", dataIndex: "name" }, { title: "Ảnh đã làm", dataIndex: "worked" },
        { title: "Ảnh được duyệt", dataIndex: "accepted" }, { title: "Lượt trả sửa", dataIndex: "returned" }]} />}
    <Select aria-label="Trạng thái công việc" value={filter} onChange={setFilter} style={{ width: 220 }} options={[
      { value: "validation", label: "Chờ review" }, { value: "annotation", label: "Gán nhãn / cần sửa" },
      { value: "acceptance", label: "Nghiệm thu" }, { value: "all", label: "Tất cả" },
    ]} />
    <Table rowKey="id" size="small" dataSource={rows} pagination={{ pageSize: 10 }} scroll={{ x: 700 }} columns={[
      { title: "Job", dataIndex: "id", render: (id: number, job: EngagementJob) => <Link to={`/tasks/${job.task_id}/jobs/${id}`}>#{id}</Link> },
      { title: "Ảnh", dataIndex: "images" }, { title: "Đã gán", dataIndex: "worked" }, { title: "Đã duyệt", dataIndex: "accepted" }, { title: "Cần sửa", dataIndex: "rejected" },
      {
        title: "Trạng thái",
        render: (_: string, job: EngagementJob) => <Tag>{job.state === "completed" ? "Hoàn thành" :
          job.state === "rejected" ? job.assignee_id ? "Cần sửa" : "Chờ chuyển người" :
            job.stage === "validation" ? "Chờ review" : job.stage === "acceptance" ? "Chờ nghiệm thu" : "Gán nhãn"}</Tag>,
      },
      {
        title: "Annotator",
        render: (_: string, job: EngagementJob) => <Select style={{ width: 200 }} value={job.assignee_id}
          placeholder="Chọn người nhận" disabled={busy || item.closed || job.stage !== "annotation"}
          data-testid={`engagement-assignee-${job.id}`} options={item.members.map((member) => ({ value: member.id, label: member.name }))}
          onChange={(id: number) => { void perform(() => assignEngagementJob(item.id, job.id, id)); }} />,
      },
    ]} />
  </Space>;
}

type PartnerForm = { name: string; reviewers: number[]; annotators: number[]; dataset: string; partner: number };

export default function PartnerWorkforcePanel(): JSX.Element | null {
  const query = useQuery({ queryKey: ["partner-engagements"], queryFn: ({ signal }) => getEngagements(signal), staleTime: 0 });
  const partners = useQuery({ queryKey: ["annotation-partners"], queryFn: ({ signal }) => getAnnotationPartners(signal), enabled: !!query.data?.admin });
  const [dialog, setDialog] = useState<"partner" | "dataset" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form] = Form.useForm<PartnerForm>();
  async function refresh(): Promise<void> { await query.refetch(); }
  async function create(values: PartnerForm): Promise<void> {
    setBusy(true); setError(null);
    try {
      if (dialog === "partner") {
        const { reviewers } = values;
        const members = [...new Set([...values.annotators, ...reviewers])];
        await createAnnotationPartner(values.name, members.map((id) => ({
          user_id: id, reviewer: reviewers.includes(id),
        })));
        await partners.refetch();
      } else { await createEngagement(values.dataset, values.partner); }
      await refresh(); setDialog(null); form.resetFields();
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  if (!query.data && !query.error) return null;
  if (query.data && !query.data.admin && !query.data.items.length) return null;
  const people = query.data?.people.map((person) => ({ value: person.id, label: person.name })) ?? [];
  return <section data-testid="partner-workforce" style={{
    padding: 24,
    margin: "16px 0",
    border: "1px solid var(--color-border)",
    borderRadius: 8,
    minWidth: 0,
    flexShrink: 0,
    maxHeight: "55vh",
    overflow: "auto",
  }}>
    <Space wrap style={{ marginBottom: 16 }}><h3 style={{ margin: 0 }}>Đối tác & công việc</h3>
      <Button onClick={() => { void refresh(); }}>Làm mới</Button>
      {query.data?.admin && <><Button data-testid="partner-create" onClick={() => setDialog("partner")}>Thêm đối tác</Button>
        <Button type="primary" data-testid="engagement-create" onClick={() => setDialog("dataset")}>Giao dataset</Button></>}
    </Space>
    {(query.error || partners.error) && <Alert type="error" message={String(query.error ?? partners.error)} />}
    <Collapse items={query.data?.items.map((item) => ({
      key: item.id,
      label: `${item.dataset_name} · ${item.partner_name}${item.closed ? " · Đã đóng" : ""}`,
      extra: `${item.jobs.reduce((sum, job) => sum + job.accepted, 0)}/${item.jobs.reduce((sum, job) => sum + job.images, 0)} ảnh đã duyệt`,
      children: <Engagement item={item} refresh={refresh} admin={query.data?.admin ?? false} />,
    }))} />
    <Modal open={dialog !== null} title={dialog === "partner" ? "Đối tác gán nhãn" : "Giao dataset"} onCancel={() => { setDialog(null); form.resetFields(); setError(null); }}
      onOk={() => form.submit()} confirmLoading={busy} destroyOnClose>
      {error && <Alert type="error" message={error} />}
      <Form form={form} layout="vertical" preserve={false} onFinish={(values: PartnerForm) => { void create(values); }}>
        {dialog === "partner" ? <>
          <Form.Item name="name" label="Tên đối tác" rules={[{ required: true }]}><Input maxLength={200} /></Form.Item>
          <Form.Item name="reviewers" label="Reviewer" rules={[{ required: true }]}><Select mode="multiple" options={people} optionFilterProp="label" /></Form.Item>
          <Form.Item name="annotators" label="Annotator" rules={[{ required: true }]}><Select mode="multiple" options={people} optionFilterProp="label" /></Form.Item>
        </> : <>
          <Form.Item name="partner" label="Đối tác" rules={[{ required: true }]}><Select options={partners.data?.map((item) => ({ value: item.id, label: item.name }))} /></Form.Item>
          <Form.Item name="dataset" label="Dataset" rules={[{ required: true }]}><Select showSearch optionFilterProp="label"
            options={query.data?.datasets.map((item) => ({ value: item.id, label: item.name }))} /></Form.Item>
        </>}
      </Form>
    </Modal>
  </section>;
}
