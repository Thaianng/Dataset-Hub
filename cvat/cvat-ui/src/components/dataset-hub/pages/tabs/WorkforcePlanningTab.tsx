import { formatMessage, translate } from "i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Form, Select, Skeleton, Table, Tag,
} from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useCurrentUser } from "../../api/useCurrentUser";
import {
  getWorkforcePlanning, previewWorkforceAllocation, saveWorkforceTeam,
  applyWorkforceAllocation,
  type WorkforcePlanning, type WorkforcePreview, type WorkforceTeamDraft,
} from "../../api/client";

function PlanningForms({ datasetId, data, onShowJobs }: { datasetId: string; data: WorkforcePlanning; onShowJobs:
() => void }): JSX.Element {
  const [teamForm] = Form.useForm<Omit<WorkforceTeamDraft, "revision">>();
  const [teamRevision, setTeamRevision] = useState(data.team?.revision ?? 0);
  const quotaRevision = data.quota?.revision ?? 0;
  const activeLimit = data.active_max_jobs;
  const user = useCurrentUser();
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [teamDirty, setTeamDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [preview, setPreview] = useState<WorkforcePreview | null>(null);
  const managerId = Form.useWatch("manager_id", teamForm);
  const reviewerIds = Form.useWatch("reviewer_ids", teamForm) ?? [];
  const annotatorIds = Form.useWatch("annotator_ids", teamForm) ?? [];
  const roleOptions = (excluded: string[]): { value: string; label: string; disabled: boolean; "data-testid": string; }[] => data.people.map((person) => ({
    value: person.id,
    label: person.name,
    disabled: excluded.includes(person.id),
    "data-testid": `workforce-role-option-${person.id}`,
  }));
  async function saveTeam(values: Omit<WorkforceTeamDraft, "revision">): Promise<void> {
    setBusy(true); setError(null); setNotice(null); setPreview(null);
    try {
      const saved = await saveWorkforceTeam(datasetId, { ...values, revision: teamRevision });
      setTeamRevision(saved.revision); setTeamDirty(false);
      setNotice(data.auto_allocation ?
        translate("Đã lưu đội ngũ. Hệ thống tự cân bằng phần việc chưa làm khi thêm annotator.") : translate("Đã lưu đội ngũ."));
      void client.invalidateQueries({ queryKey: ["dataset", user?.user_id, datasetId, "workforce"] });
    } catch (reason) { setError(String(reason)); } finally { setBusy(false); }
  }
  async function showPreview(): Promise<void> {
    setBusy(true); setError(null); setPreview(null);
    try { setPreview(await previewWorkforceAllocation(datasetId)); } catch (reason) {
      setError(String(reason));
    } finally { setBusy(false); }
  }
  async function allocate(): Promise<void> {
    setBusy(true); setError(null); setNotice(null);
    try {
      const result = await applyWorkforceAllocation(datasetId, teamRevision, quotaRevision);
      setPreview(null);
      setNotice(formatMessage("Đã giao {0} job. {1} job trong hàng chờ sẽ tự được giao khi có quota.", [String(result.assigned), String(result.waiting)]));
      void client.invalidateQueries({ queryKey: ["workforce-planning", user?.user_id, datasetId] });
      void client.invalidateQueries({ queryKey: ["dataset", user?.user_id, datasetId, "workforce"] });
    } catch (reason) { setError(String(reason)); } finally { setBusy(false); }
  }
  return <div className="workforce-planning" data-testid="workforce-planning">
    <details className="workforce-planning-card" data-testid="workforce-assignment-policy">
      <summary>{translate("Quy tắc giao việc & thay đổi nhân sự")}</summary>
      <ul>
        <li>{translate("Thêm annotator: tự cân bằng job chưa bắt đầu và ảnh chưa làm có tracking đầy đủ. Ảnh đã sửa hoặc đã kiểm tra giữ ở người cũ; không tách tài liệu.")}</li>
        <li>{translate("Bỏ annotator: job chưa bắt đầu tự chuyển cho người còn quota hoặc vào hàng chờ. Job đã bắt đầu phải được người phụ trách chuyển giao trong tab Công việc trước khi bỏ người.")}</li>
        <li>{translate("Reject dưới ngưỡng: người cũ sửa tiếp. Chạm ngưỡng: chuyển cả job cho người đủ điều kiện.")}</li>
        <li>{translate("Không còn người đủ quota: job vào hàng chờ, tự giao khi có chỗ.")}</li>
        <li>{translate("Xóa phân công: lưu nhãn đã Save trước khi xóa task; giữ ảnh, phiên bản và bộ đếm reject.")}</li>
      </ul>
    </details>
    {error && <Alert type="error" showIcon message={error} action={error.includes(translate("Chuyển giao job đã bắt đầu")) ?
      <Button size="small" onClick={onShowJobs} data-testid=
        "workforce-open-handoff">{translate("Mở Công việc để chuyển giao")}</Button> : undefined} />}
    {notice && <Alert type="success" showIcon message={notice} />}
    {data.allocation_error && <Alert type="error" showIcon message={translate("Phân công tự động đang chờ xử lý")} description={
      data.allocation_error} />}
    <div className="workforce-planning-grid">
      <section className="workforce-planning-card">
        <h3>{translate("Đội ngũ dataset")}</h3><p>{translate("Người phụ trách có thể đồng thời duyệt nhãn. Annotator cần là người khác để có bước kiểm tra độc lập.")}</p>
        {data.auto_allocation && <p role="status" data-testid="workforce-allocation-status">{
          data.allocated_team_revision === teamRevision ? translate("Tự động phân công đang bật") :
            translate("Đang áp dụng đội ngũ mới…")}</p>}
        <Form form={teamForm} layout="vertical" initialValues={data.team ?? undefined} onFinish={saveTeam} disabled=
          {busy}
        onValuesChange={(changed) => {
          if (changed.manager_id) {
            teamForm.setFieldsValue({
              annotator_ids: annotatorIds.filter((id: string) => id !== changed.manager_id),
            });
          }
          setTeamDirty(true); setPreview(null); setNotice(null); setError(null);
        }}>
          <Form.Item name="manager_id" label={translate("Người phụ trách")} extra=
            {translate("Nghiệm thu sau khi reviewer hoàn tất kiểm tra.")} rules={[{
            required: true,
            message:
             translate("Chọn người phụ trách dataset."),
          }]}>
            <Select data-testid="workforce-team-manager" showSearch optionFilterProp="label" options={
              data.people.filter((person) => !person.annotator_only).map((person) => ({
                value: person.id,
                label: person.name,
                disabled: annotatorIds.includes(person.id),
                "data-testid": `workforce-manager-option-${person.id}`,
              }))} />
          </Form.Item>
          <Form.Item name="reviewer_ids" label={translate("Reviewer")} extra=
            {translate("Kiểm tra nhãn và chuyển job sang người phụ trách nghiệm thu.")}
          rules={[{
            required: true, type: "array", min: 1, message: translate("Chọn ít nhất một reviewer."),
          }]}>
            <Select data-testid="workforce-team-reviewers" mode="multiple" optionFilterProp="label"
              options={roleOptions(annotatorIds)} />
          </Form.Item>
          <Form.Item name="annotator_ids" label={translate("Annotator")} extra=
            {translate("Nhận job để gán nhãn; không đồng thời giữ vai trò duyệt trong dataset này.")}
          rules={[{
            required: true, type: "array", min: 1, message: translate("Chọn ít nhất một annotator."),
          }]}>
            <Select data-testid="workforce-team-annotators" mode="multiple" optionFilterProp="label"
              options={roleOptions([managerId, ...reviewerIds].filter((id): id is string => Boolean(id)))} />
          </Form.Item>
          <Button htmlType="submit" loading={busy} data-testid="workforce-team-save">{translate("Lưu đội ngũ")}</Button>
        </Form>
      </section>
      <section className="workforce-planning-card">
        <h3>{translate("Giới hạn phân công")}</h3>
        <p data-testid="workforce-capacity-status">{activeLimit === null ? translate("Chưa áp dụng quota chung.") :
          formatMessage("Tối đa {0} job active / người, kèm quota ảnh riêng của từng người.", [String(activeLimit)])}</p>
        <p>{translate("Quota dùng chung trên mọi dataset. Job đang gán nhãn và cần sửa được tính vào tải; job chờ duyệt không chiếm quota.")}</p>
        {data.can_edit_quota ? <Link to="/admin/users" className="btn" data-testid=
          "workforce-capacity-accounts">{translate("Quản lý quota tại Tài khoản")}</Link> :
          <p>{translate("Liên hệ Admin Hub để điều chỉnh quota.")}</p>}
      </section>
    </div>
    <section className="workforce-planning-card">
      <div className="workforce-toolbar"><h3>{translate("Xem trước phân công")}</h3><Button data-testid="workforce-preview"
        disabled={!teamRevision || !quotaRevision || teamDirty || busy} loading={busy} onClick={() => {
          void showPreview();
        }}>{translate("Tính phương án")}</Button></div>
      {(teamDirty) && <p role="status">{translate("Có thay đổi chưa lưu. Lưu đội ngũ trước khi tính phương án.")}</p>}
      <p>{translate("Chia theo tải ảnh, quota ảnh và quota job tại thời điểm tính, chưa giữ chỗ hay giao việc. Lưu các thay đổi trước khi tính.")}</p>
      {preview && <><p>{preview.items.length}{` ${translate("job chưa giao ·")} `}{preview.waiting}{` ${translate("job chờ vì hết quota")}`}</p>
        <Table data-testid="workforce-preview-table" rowKey="job_id" dataSource={preview.items} pagination={{ pageSize: 20, showSizeChanger: false }} columns={[
          { title: translate("Job"), dataIndex: "job_id", render: (id: number) => `#${id}` },
          { title: translate("Ảnh / trang"), dataIndex: "images" },
          {
            title: translate("Annotator đề xuất"),
            key: "person",
            render: (_, row) => (row.assignee_id ?
              data.people.find((person) => person.id === row.assignee_id)?.name : <Tag color="orange">{translate("Hàng chờ")}</Tag>),
          },
        ]} />
        <Button type="primary" data-testid="workforce-allocate" loading={busy}
          disabled={activeLimit === null || teamDirty || busy || !preview.items.length}
          onClick={() => { void allocate(); }}>{translate("Phân công tự động")}</Button>
      </>}
    </section>
  </div>;
}

export default function WorkforcePlanningTab({ datasetId, onShowJobs }: { datasetId: string; onShowJobs: () =>
void }): JSX.Element {
  const user = useCurrentUser();
  const query = useQuery({
    queryKey: ["workforce-planning", user?.user_id, datasetId],
    queryFn: () => getWorkforcePlanning(datasetId),
    refetchInterval: 5000,
  });
  if (query.isError) return <Alert type="error" message={query.error.message} showIcon />;
  if (!query.data) return <Skeleton active />;
  return <PlanningForms key={datasetId} datasetId={datasetId} data={query.data} onShowJobs={onShowJobs} />;
}
