import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import {
  Alert, Button, Form, InputNumber, Modal, Select, Steps, Table, Tag,
} from "antd";
import { Link } from "react-router-dom";
import {
  previewRedistribution, redistributePartnerJobs, type DatasetEngagement, type RedistributionDraft,
  type RedistributionPlan, type RedistributionResult,
} from "../api/client";

type Props = { item: DatasetEngagement; onClose: () => void; refresh: () => Promise<void> };

export default function RedistributeJobsDialog({ item, onClose, refresh }: Props): JSX.Element {
  const [form] = Form.useForm<RedistributionDraft>();
  const [draft, setDraft] = useState<RedistributionDraft | null>(null);
  const [plan, setPlan] = useState<RedistributionPlan | null>(null);
  const [result, setResult] = useState<RedistributionResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [operationId, setOperationId] = useState(crypto.randomUUID());
  const person = (id: number): string => item.members.find((member) => member.id === id)?.name ?? `#${id}`;
  async function preview(values: RedistributionDraft): Promise<void> {
    setBusy(true); setError(null);
    try {
      setPlan(await previewRedistribution(item.id, values)); setDraft(values); setOperationId(crypto.randomUUID());
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  async function confirm(): Promise<void> {
    if (!plan || !draft) return;
    setBusy(true); setError(null);
    try {
      setResult(await redistributePartnerJobs(item.id, draft, plan.signature, operationId)); await refresh();
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  return <Modal rootClassName="dataset-hub-page" open title={translate("Chia lại ảnh chưa hoàn tất")} width={860} className="partner-redistribute-dialog"
    onCancel={busy ? undefined : onClose} maskClosable={!busy} closable={!busy} footer={null}>
    <Steps size="small" current={result ? 2 : plan ? 1 : 0} items={[{ title: translate("Chọn công việc") }, { title: translate("Xem phân bổ") }, { title: translate("Hoàn tất") }]} />
    {error && <Alert type="error" showIcon message={error} />}
    {result ? <>
      <Alert type="success" showIcon message={formatMessage("Đã chuyển {0} ảnh vào {1} job mới", [result.images.toLocaleString(intlLocale), String(result.jobs.length)])} />
      <Table rowKey="job_id" size="small" pagination={false} dataSource={result.jobs} columns={[
        { title: translate("Job mới"), render: (_, job: RedistributionResult["jobs"][number]) => <Link data-testid={`redistribution-job-${job.job_id}`} to={`/tasks/${job.task_id}/jobs/${job.job_id}`}>#{job.job_id}</Link> },
        { title: translate("Annotator"), dataIndex: "user_id", render: person }, { title: translate("Ảnh"), dataIndex: "images" },
      ]} />
      <div className="partner-dialog-actions"><Button type="primary" onClick={onClose} data-testid="redistribution-done">{translate("Đóng")}</Button></div>
    </> : plan ? <>
      <div className="partner-allocation-summary" data-testid="redistribution-summary"><div><strong>{plan.images.toLocaleString(intlLocale)}</strong><span>{translate("ảnh chuyển")}</span></div>
        <div><strong>{plan.allocations.length}</strong><span>{translate("job mới")}</span></div><div><strong>{plan.protected_images.toLocaleString(intlLocale)}</strong><span>{translate("ảnh giữ lại")}</span></div></div>
      {plan.conflicts.map((conflict) => <Alert key={conflict} type="error" showIcon message={conflict} />)}
      <Table rowKey={(_, index) => String(index)} size="small" pagination={{ pageSize: 6 }} dataSource={plan.allocations} columns={[
        { title: "Task", dataIndex: "task_id", render: (id: number) => `#${id}` },
        { title: translate("Annotator"), dataIndex: "user_id", render: person }, { title: translate("Ảnh"), dataIndex: "images" },
        {
          title: translate("Job nguồn"),
          dataIndex: "sources",
          render: (sources: Record<string, number[]>) => Object.keys(sources).map((id) => `#${id}`).join(", "),
        },
      ]} />
      {plan.skipped.length > 0 && <details className="partner-retained-jobs"><summary>{translate("Ảnh giữ ở job hiện tại")}</summary>
        {plan.skipped.map((job) => (
          <p key={job.job_id}><Tag>#{job.job_id} · {job.images} ảnh</Tag>{job.reason}</p>
        ))}</details>}
      <div className="partner-dialog-actions"><Button disabled={busy}
        onClick={() => { setPlan(null); setError(null); }} data-testid="redistribution-back">{translate("Điều chỉnh")}</Button>
      <Button type="primary" loading={busy} disabled={plan.conflicts.length > 0 || plan.images === 0} onClick={() => { void confirm(); }} data-testid="redistribution-confirm">{translate("Xác nhận chia lại")}</Button></div>
    </> : <>
      <p className="partner-dialog-hint">{translate("Ảnh đã duyệt và job đang chờ duyệt được giữ nguyên.")}</p>
      <Form form={form} layout="vertical" initialValues={{ job_ids: [], user_ids: [], images_per_job: 50 }} onFinish={(values: RedistributionDraft) => { void preview(values); }}>
        <Form.Item label={translate("Job nguồn")} name="job_ids" rules={[{ required: true, type: "array", min: 1 }]}>
          <Select showSearch mode="multiple" data-testid="redistribution-sources" optionFilterProp="label" options={item.jobs.filter((job) => job.stage === "annotation").map((job) => ({ value: job.id, label: `#${job.id} · ${job.images} ảnh · ${job.assignee_id ? person(job.assignee_id) : translate("Chưa giao")}` }))} /></Form.Item>
        <Form.Item label={translate("Annotator nhận việc")} name="user_ids" rules={[{ required: true, type: "array", min: 1 }]}>
          <Select showSearch mode="multiple" data-testid="redistribution-targets" optionFilterProp="label" options={item.members.map((member) => ({ value: member.id, label: member.name }))} /></Form.Item>
        <Form.Item label={translate("Tối đa ảnh/job mới")} name="images_per_job" rules={[{ required: true }]}><InputNumber data-testid="redistribution-size" min={1} max={10000} /></Form.Item>
        <div className="partner-dialog-actions"><Button onClick={onClose}>{translate("Hủy")}</Button><Button type="primary" htmlType="submit" loading={busy} data-testid="redistribution-preview">{translate("Xem phân bổ")}</Button></div>
      </Form>
    </>}
  </Modal>;
}
