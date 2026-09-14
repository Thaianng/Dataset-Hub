import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Form, InputNumber, Select, Skeleton, Table, Tag } from "antd";
import { useState } from "react";
import { useCurrentUser } from "../../api/useCurrentUser";
import {
  getWorkforcePlanning, previewWorkforceAllocation, saveWorkforceQuota, saveWorkforceTeam,
  activateWorkforceCapacity, applyWorkforceAllocation,
  type WorkforcePlanning, type WorkforcePreview, type WorkforceQuotaDraft, type WorkforceTeamDraft,
} from "../../api/client";

function PlanningForms({ datasetId, data }: { datasetId: string; data: WorkforcePlanning }): JSX.Element {
  const [teamForm] = Form.useForm<Omit<WorkforceTeamDraft, "revision">>();
  const [teamRevision, setTeamRevision] = useState(data.team?.revision ?? 0);
  const [quotaRevision, setQuotaRevision] = useState(data.quota?.revision ?? 0);
  const [capacityRevision, setCapacityRevision] = useState(data.capacity_revision);
  const [activeLimit, setActiveLimit] = useState(data.active_max_jobs);
  const user = useCurrentUser();
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [teamDirty, setTeamDirty] = useState(false);
  const [quotaDirty, setQuotaDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [preview, setPreview] = useState<WorkforcePreview | null>(null);
  const managerId = Form.useWatch("manager_id", teamForm);
  const reviewerIds = Form.useWatch("reviewer_ids", teamForm) ?? [];
  const annotatorIds = Form.useWatch("annotator_ids", teamForm) ?? [];
  const roleOptions = (excluded: string[]) => data.people.map((person) => ({
    value: person.id, label: person.name, disabled: excluded.includes(person.id),
    "data-testid": `workforce-role-option-${person.id}`,
  }));
  async function saveTeam(values: Omit<WorkforceTeamDraft, "revision">): Promise<void> {
    setBusy(true); setError(null); setNotice(null); setPreview(null);
    try {
      const saved = await saveWorkforceTeam(datasetId, { ...values, revision: teamRevision });
      setTeamRevision(saved.revision); setTeamDirty(false);
      setNotice(data.auto_allocation ? "Đã lưu đội ngũ. Hệ thống tự cân bằng job chưa bắt đầu khi có thêm annotator." : "Đã lưu đội ngũ.");
      void client.invalidateQueries({ queryKey: ["dataset", user?.user_id, datasetId, "workforce"] });
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }
  async function saveQuota(values: Omit<WorkforceQuotaDraft, "revision">): Promise<void> {
    setBusy(true); setError(null); setNotice(null); setPreview(null);
    try {
      const saved = await saveWorkforceQuota(datasetId, { ...values, revision: quotaRevision });
      setQuotaRevision(saved.revision); setQuotaDirty(false); setNotice("Đã lưu quota nháp toàn hệ thống.");
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }
  async function showPreview(): Promise<void> {
    setBusy(true); setError(null); setPreview(null);
    try { setPreview(await previewWorkforceAllocation(datasetId)); }
    catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }
  async function activateCapacity(): Promise<void> {
    setBusy(true); setError(null); setNotice(null);
    try {
      const saved = await activateWorkforceCapacity(datasetId, quotaRevision, capacityRevision);
      setCapacityRevision(saved.capacity_revision); setActiveLimit(saved.active_max_jobs);
      setNotice("Đã áp dụng quota job và reject. Luồng duyệt: Reviewer → Người phụ trách nghiệm thu.");
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }
  async function allocate(): Promise<void> {
    setBusy(true); setError(null); setNotice(null);
    try {
      const result = await applyWorkforceAllocation(datasetId, teamRevision, quotaRevision);
      setPreview(null);
      setNotice(`Đã giao ${result.assigned} job. ${result.waiting} job trong hàng chờ sẽ tự được giao khi có quota.`);
      void client.invalidateQueries({ queryKey: ["workforce-planning", user?.user_id, datasetId] });
      void client.invalidateQueries({ queryKey: ["dataset", user?.user_id, datasetId, "workforce"] });
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }
  return <div className="workforce-planning" data-testid="workforce-planning">
    <details className="workforce-planning-card" data-testid="workforce-assignment-policy">
      <summary>Quy tắc giao việc & thay đổi nhân sự</summary>
      <ul>
        <li>Thêm annotator: tự cân bằng job chưa bắt đầu khi phân công tự động đã bật; giữ job đang làm và cả tài liệu.</li>
        <li>Reject dưới ngưỡng: người cũ sửa tiếp. Chạm ngưỡng: chuyển cả job cho người đủ điều kiện.</li>
        <li>Không còn người đủ quota: job vào hàng chờ, tự giao khi có chỗ.</li>
        <li>Xóa phân công: lưu nhãn đã Save trước khi xóa task; giữ ảnh, phiên bản và bộ đếm reject.</li>
      </ul>
    </details>
    {error && <Alert type="error" showIcon message={error} />}
    {notice && <Alert type="success" showIcon message={notice} />}
    {data.allocation_error && <Alert type="error" showIcon message="Phân công tự động đang chờ xử lý" description={data.allocation_error} />}
    <div className="workforce-planning-grid">
      <section className="workforce-planning-card">
        <h3>Đội ngũ dataset</h3><p>Mỗi người giữ một vai trò riêng: gán nhãn, kiểm tra hoặc nghiệm thu.</p>
        {data.auto_allocation && <p role="status" data-testid="workforce-allocation-status">{data.allocated_team_revision === teamRevision ? "Tự động phân công đang bật" : "Đang áp dụng đội ngũ mới…"}</p>}
        <Form form={teamForm} layout="vertical" initialValues={data.team ?? undefined} onFinish={saveTeam} disabled={busy}
          onValuesChange={(changed) => {
            if (changed.manager_id) {
              teamForm.setFieldsValue({
                reviewer_ids: reviewerIds.filter((id: string) => id !== changed.manager_id),
                annotator_ids: annotatorIds.filter((id: string) => id !== changed.manager_id),
              });
            }
            setTeamDirty(true); setPreview(null); setNotice(null); setError(null);
          }}>
          <Form.Item name="manager_id" label="Người phụ trách" extra="Nghiệm thu sau khi reviewer hoàn tất kiểm tra." rules={[{ required: true, message: "Chọn người phụ trách dataset." }]}>
            <Select data-testid="workforce-team-manager" showSearch optionFilterProp="label" options={data.people.filter((person) => !person.annotator_only).map((person) => ({
              value: person.id, label: person.name, disabled: reviewerIds.includes(person.id) || annotatorIds.includes(person.id),
              "data-testid": `workforce-manager-option-${person.id}`,
            }))} />
          </Form.Item>
          <Form.Item name="reviewer_ids" label="Reviewer" extra="Kiểm tra nhãn và chuyển job sang người phụ trách nghiệm thu."
            rules={[{ required: true, type: "array", min: 1, message: "Chọn ít nhất một reviewer." }]}>
            <Select data-testid="workforce-team-reviewers" mode="multiple" optionFilterProp="label"
              options={roleOptions([managerId, ...annotatorIds].filter((id): id is string => Boolean(id)))} />
          </Form.Item>
          <Form.Item name="annotator_ids" label="Annotator" extra="Nhận job để gán nhãn; không đồng thời giữ vai trò duyệt trong dataset này."
            rules={[{ required: true, type: "array", min: 1, message: "Chọn ít nhất một annotator." }]}>
            <Select data-testid="workforce-team-annotators" mode="multiple" optionFilterProp="label"
              options={roleOptions([managerId, ...reviewerIds].filter((id): id is string => Boolean(id)))} />
          </Form.Item>
          <Button htmlType="submit" loading={busy} data-testid="workforce-team-save">Lưu đội ngũ</Button>
        </Form>
      </section>
      <section className="workforce-planning-card">
        <h3>Quota toàn hệ thống</h3><p>Job active gồm đang gán nhãn và cần sửa trên tất cả dataset.</p>
        <p data-testid="workforce-capacity-status">{activeLimit === null ? "Chưa áp dụng giới hạn" : `Đang áp dụng: ${activeLimit} job active / người`}</p>
        <Form layout="vertical" initialValues={data.quota ?? undefined} onFinish={saveQuota} disabled={busy || !data.can_edit_quota}
          onValuesChange={() => { setQuotaDirty(true); setPreview(null); setNotice(null); }}>
          <Form.Item name="max_active_jobs" label="Job active tối đa / người" rules={[{ required: true }]}>
            <InputNumber data-testid="workforce-quota-active" min={1} max={1000} precision={0} />
          </Form.Item>
          <Form.Item name="max_rejections_per_unit" label="Số lần reject tối đa / annotator / job" extra="Mỗi lần reviewer trả job để sửa được tính một lần. Chạm ngưỡng, annotator đó sẽ không nhận lại job này." rules={[{ required: true }]}> 
            <InputNumber data-testid="workforce-quota-rejections" min={1} max={100} precision={0} />
          </Form.Item>
          {data.can_edit_quota ? <div className="workforce-planning-actions">
            <Button htmlType="submit" loading={busy} data-testid="workforce-quota-save">Lưu cấu hình</Button>
            <Button onClick={() => void activateCapacity()} disabled={!quotaRevision || quotaDirty || busy} data-testid="workforce-capacity-activate">Áp dụng quota & luồng duyệt</Button>
          </div> : <p>Admin Hub thiết lập quota dùng chung.</p>}
        </Form>
      </section>
    </div>
    <section className="workforce-planning-card">
      <div className="workforce-toolbar"><h3>Xem trước phân công</h3><Button data-testid="workforce-preview" disabled={!teamRevision || !quotaRevision || teamDirty || quotaDirty || busy} loading={busy} onClick={() => void showPreview()}>Tính phương án</Button></div>
      {(teamDirty || quotaDirty) && <p role="status">Có thay đổi chưa lưu. Lưu đội ngũ và quota trước khi tính phương án.</p>}
      <p>Chia theo tải ảnh và quota job tại thời điểm tính, chưa giữ chỗ hay giao việc. Lưu các thay đổi trước khi tính.</p>
      {preview && <><p>{preview.items.length} job chưa giao · {preview.waiting} job chờ vì hết quota</p>
        <Table data-testid="workforce-preview-table" rowKey="job_id" dataSource={preview.items} pagination={{ pageSize: 20, showSizeChanger: false }} columns={[
          { title: "Job", dataIndex: "job_id", render: (id: number) => `#${id}` },
          { title: "Ảnh / trang", dataIndex: "images" },
          { title: "Annotator đề xuất", key: "person", render: (_, row) => row.assignee_id ? data.people.find((person) => person.id === row.assignee_id)?.name : <Tag color="orange">Hàng chờ</Tag> },
        ]} />
        <Button type="primary" data-testid="workforce-allocate" loading={busy}
          disabled={activeLimit === null || teamDirty || quotaDirty || busy || !preview.items.length}
          onClick={() => void allocate()}>Phân công tự động</Button>
      </>}
    </section>
  </div>;
}

export default function WorkforcePlanningTab({ datasetId }: { datasetId: string }): JSX.Element {
  const user = useCurrentUser();
  const query = useQuery({ queryKey: ["workforce-planning", user?.user_id, datasetId], queryFn: () => getWorkforcePlanning(datasetId), refetchInterval: 5000 });
  if (query.isError) return <Alert type="error" message={query.error.message} showIcon />;
  if (!query.data) return <Skeleton active />;
  return <PlanningForms key={datasetId} datasetId={datasetId} data={query.data} />;
}
