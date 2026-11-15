import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useHistory, useLocation } from "react-router-dom";
import {
  Alert, Button, Empty, Modal, Select, Table, Tabs, Tag,
} from "antd";
import {
  ReloadOutlined, UserOutlined, TeamOutlined, ClockCircleOutlined, CheckCircleOutlined,
} from "@ant-design/icons";
import { useCurrentUser } from "../../api/useCurrentUser";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import {
  getCVATReviewSummary, assignWorkforceJob, getWorkforce, submitWorkforceJob, reviewWorkforceJob,
} from "../../api/client";
import type { WorkforceJob } from "../../api/client";
import MembersTab from "./MembersTab";
import WorkforcePlanningTab from "./WorkforcePlanningTab";
import LabelingTab from "./LabelingTab";
import UntouchedTransferModal from "./UntouchedTransferModal";
import type { DatasetResponse } from "../../api/types";
import "./workforce.css";

function jobStatus(job: WorkforceJob): { label: string; color: string } {
  if (job.state === "rejected") return { label: "Cần sửa lại", color: "red" };
  if (job.stage === "acceptance" && job.state === "completed") return { label: "Đã nghiệm thu", color: "green" };
  if (job.stage === "acceptance" && job.two_level_review) return { label: "Chờ nghiệm thu", color: "purple" };
  if (job.stage !== "annotation" || job.state === "completed") return { label: "Chờ reviewer", color: "orange" };
  if (job.state === "in progress") return { label: "Đang làm", color: "blue" };
  return { label: job.assignee_id ? "Chưa bắt đầu" : "Chưa giao", color: "default" };
}

export default function WorkforceTab({ dataset }: { dataset: DatasetResponse }): JSX.Element {
  const datasetId = dataset.dataset_id;
  const history = useHistory();
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const selected = params.get("tab") === "labeling" ? "tasks" : params.get("personnel");
  const tab = selected && ["jobs", "planning", "tasks", "members"].includes(selected) ? selected : "jobs";
  function setTab(next: string): void {
    const search = new URLSearchParams(location.search);
    search.set("tab", "members");
    search.set("personnel", next);
    search.delete("v");
    history.push({ ...location, search: search.toString() });
  }
  const [page, setPage] = useState(1);
  const [mine, setMine] = useState(false);
  const [person, setPerson] = useState<number | null>(null);
  const [status, setStatus] = useState("all");
  const [actionError, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [transferJob, setTransferJob] = useState<WorkforceJob | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const currentUser = useCurrentUser();
  const client = useQueryClient();
  const scope = ["dataset", currentUser?.user_id, datasetId];
  const reviewSummary = useQuery({ queryKey: [...scope, "review-summary"], queryFn: () => getCVATReviewSummary(datasetId) });
  const jobsQuery = useQuery({
    queryKey: [...scope, "workforce", page, mine, person, status],
    queryFn: () => getWorkforce(datasetId, page, mine, person, status),
    enabled: !!reviewSummary.data && !reviewSummary.data.engagement_id,
    refetchInterval: 30_000,
  });
  const { data } = jobsQuery;
  const error = actionError ?? jobsQuery.error?.message;
  const loading = jobsQuery.isFetching;
  function refresh(): void {
    setError(null);
    void client.invalidateQueries({ queryKey: scope });
  }

  async function assign(job: number, user: number | null): Promise<void> {
    setBusy(job); setError(null);
    try { await assignWorkforceJob(datasetId, job, user); refresh(); } catch (reason) {
      setError(String(reason));
    } finally { setBusy(null); }
  }

  function submit(job: WorkforceJob): void {
    Modal.confirm({
      title: `Gửi duyệt job #${job.id}?`,
      content: "Hãy Save trong màn gán nhãn trước. Job sẽ được chuyển sang chờ kiểm tra.",
      okText: "Gửi duyệt",
      cancelText: "Hủy",
      onOk: async () => {
        setBusy(job.id); setError(null);
        try { await submitWorkforceJob(datasetId, job.id); refresh(); } catch (reason) {
          setError(String(reason));
          throw reason;
        } finally { setBusy(null); }
      },
    });
  }

  function review(job: WorkforceJob, action: "review" | "accept" | "reject"): void {
    Modal.confirm({
      title: action === "reject" ? `Trả lại job #${job.id}?` : action === "review" ?
        `Chuyển job #${job.id} sang nghiệm thu?` : `Nghiệm thu job #${job.id}?`,
      content: action === "reject" ?
        "Trả cả job về sửa và tính một lượt reject cho annotator đang nhận job này. Khi chạm ngưỡng, hệ thống chuyển job cho người khác đủ quota hoặc đưa vào hàng chờ." : "Xác nhận đã kiểm tra toàn bộ nội dung job.",
      okButtonProps: { id: "workforce-review-confirm" },
      okText: "Xác nhận",
      cancelText: "Hủy",
      onOk: async () => {
        setBusy(job.id); setError(null);
        try { await reviewWorkforceJob(datasetId, job.id, action); refresh(); } catch (reason) {
          setError(String(reason)); throw reason;
        } finally { setBusy(null); }
      },
    });
  }

  if (reviewSummary.isLoading) return <div role="status">Đang tải phân công…</div>;
  if (reviewSummary.error) return <Alert type="error" showIcon message={String(reviewSummary.error)} />;
  if (reviewSummary.data?.engagement_id) {
    return <div className="hub-workforce">
      <DatasetTabHeader title="Đợt giao đối tác" description={`Đợt #${reviewSummary.data.engagement_id}`} actions={null} />
      <Button type="primary" data-testid="dataset-partner-work" onClick={() => history.push("/admin/partners")}>Theo dõi và nghiệm thu</Button>
    </div>;
  }
  const manager = data?.manager === true;
  return <div className="hub-workforce" data-testid="workforce-panel">
    <DatasetTabHeader title="Nhân sự" description="Phân công gán nhãn, theo dõi tiến độ và kiểm duyệt."
      actions={<Button icon={<ReloadOutlined />} loading={loading} data-testid="workforce-refresh" onClick={() => refresh()}>Làm mới</Button>} />
    <div className="workforce-flow" aria-label="Luồng kiểm duyệt" data-testid="workforce-review-flow">
      <span><UserOutlined /> Annotator gán nhãn</span><span aria-hidden="true">→</span>
      <span><TeamOutlined /> Reviewer kiểm tra</span><span aria-hidden="true">→</span>
      <span><CheckCircleOutlined /> Phụ trách nghiệm thu</span>
    </div>
    {jobsQuery.error && <Alert type="error" showIcon message={jobsQuery.error.message} />}
    <Tabs activeKey={!manager && tab !== "jobs" ? "jobs" : tab} onChange={setTab}>
      <Tabs.TabPane key="jobs" tab={<span data-testid="workforce-jobs-tab"><UserOutlined /> Công việc</span>}>
        <div className="workforce-metrics">
          {[{ label: "Job", value: data?.total, icon: <TeamOutlined /> }, {
            label: "Chưa giao",
            value:
             data?.unassigned,
            icon: <UserOutlined />,
          },
          { label: "Chờ kiểm duyệt", value: data?.pending, icon: <ClockCircleOutlined /> }, {
            label:
               "Đã nghiệm thu",
            value: data?.approved,
            icon: <CheckCircleOutlined />,
          }]
            .map((metric) => <div className="workforce-metric" key={metric.label}>{metric.icon}<span>{
              metric.label}</span><strong>{metric.value ?? "—"}</strong></div>)}
        </div>
        <div className="workforce-toolbar">
          {manager && <Select aria-label="Phạm vi công việc" data-testid="workforce-scope" value={mine ? "mine" :
            "all"} onChange={(value) => { setMine(value === "mine"); setPage(1); }}
          options={[{ value: "all", label: "Tất cả công việc" }, { value: "mine", label: "Việc của tôi" }]} />}
          {manager && <Select aria-label="Annotator" data-testid="workforce-person" value={person ?? 0} showSearch
            optionFilterProp="label"
            onChange={(value) => { setPerson(value || null); setPage(1); }} options={[{
              value: 0,
              label:
               "Tất cả annotator",
            }, ...(data?.candidates ?? []).map((user) => ({
              value: user.id,
              label:
               user.name,
            }))]} />}
          <Select aria-label="Trạng thái công việc" data-testid="workforce-status" value={status} onChange={
            (value) => { setStatus(value); setPage(1); }} options={[
            { value: "all", label: "Tất cả trạng thái" }, { value: "unassigned", label: "Chưa giao" }, {
              value:
               "pending",
              label: "Chờ kiểm duyệt",
            }, { value: "approved", label: "Đã nghiệm thu" }]} />
        </div>
        {error && <Alert type="error" showIcon message={error} />}
        {notice && <Alert type="success" showIcon closable onClose={() => setNotice(null)} message={notice} />}
        <Table<WorkforceJob> data-testid="workforce-jobs" rowKey="id" dataSource={error ? [] : data?.items ?? []}
          loading={loading}
          scroll={{ x: 850 }} pagination={{
            current: page, pageSize: 20, total: data?.total ?? 0, showSizeChanger: false, onChange: setPage,
          }}
          locale={{
            emptyText: <Empty description="Chưa có job phù hợp với bộ lọc.">{manager && <Button data-testid=
              "workforce-create-jobs" onClick={() => setTab("tasks")}>Tạo & quản lý job</Button>}</Empty>,
          }}
          columns={[
            {
              title: "Công việc",
              key: "job",
              render: (_, job) => <div><strong>Job #{job.id}</strong><div className=
                "workforce-secondary">{job.task_name}</div></div>,
            },
            { title: "Ảnh", dataIndex: "images", width: 75 },
            {
              title: "Annotator",
              key: "assignee",
              width: 210,
              render: (_, job) => (manager ? <Select aria-label={`Giao job ${job.id}`} data-testid={
                `workforce-assignee-${job.id}`}
              value={job.assignee_id ?? 0} loading={busy === job.id} disabled={busy !== null || loading ||
                   (job.two_level_review && job.stage !== "annotation")} style={{ width: "100%" }}
              onChange={(value) => { void assign(job.id, value || null); }} options={[{
                value: 0,
                label:
                   "Chưa giao",
              }, ...(data?.candidates ?? []).map((user) => ({ value: user.id, label: user.name })),
              ...(job.assignee_id && !data?.candidates.some((user) => user.id === job.assignee_id) ? [{
                value:
                     job.assignee_id,
                label: job.assignee_name ?? `User ${job.assignee_id}`,
                disabled: true,
              }] :
                [])]} /> : job.assignee_name),
            },
            {
              title: "Trạng thái",
              key: "status",
              render: (_, job) => <Tag color={jobStatus(job).color}>{
                jobStatus(job).label}</Tag>,
            },
            {
              title: "",
              key: "actions",
              width: 225,
              render: (_, job) => <div className="workforce-actions"><Button href={
                `/tasks/${job.task_id}/jobs/${job.id}`} data-testid={`workforce-open-${job.id}`}>{
                  job.stage === "annotation" ? "Mở gán nhãn" : "Mở kiểm tra"}</Button>
              {data?.can_annotate && job.stage === "annotation" && ((manager && !job.two_level_review) ||
                   job.assignee_id === data?.current_user_id) && <Button disabled={busy !== null} data-testid={
                `workforce-submit-${job.id}`} onClick={() => submit(job)}>Gửi duyệt</Button>}
              {manager && job.stage === "annotation" && ["new", "in progress"].includes(job.state) && <Button
                disabled={busy !== null}
                data-testid={`workforce-transfer-${job.id}`} onClick={() => setTransferJob(job)}>Chuyển phần chưa
                làm</Button>}
              {job.can_review && job.two_level_review && job.stage === "acceptance" && job.state !== "completed" &&
                <Button disabled={busy !== null} data-testid={`workforce-review-${job.id}`}
                  onClick={() => review(job, "accept")}>Nghiệm thu</Button>}</div>,
            },
          ]} />
      </Tabs.TabPane>
      {manager && !data?.partner_managed && <Tabs.TabPane key="planning" tab={<span data-testid=
        "workforce-planning-tab"><TeamOutlined /> Đội ngũ & quota</span>}><WorkforcePlanningTab datasetId={
          datasetId} onShowJobs={() => setTab("jobs")} /></Tabs.TabPane>}
      {manager && <Tabs.TabPane key="tasks" tab={<span data-testid=
        "workforce-tasks-tab"><TeamOutlined /> Tạo & quản lý job</span>}><LabelingTab dataset={
          dataset} /></Tabs.TabPane>}
      {manager && <Tabs.TabPane key="members" tab={
        <span><TeamOutlined /> Quyền truy cập dữ liệu</span>}><MembersTab datasetId={datasetId} /></Tabs.TabPane>}
    </Tabs>
    {transferJob && <UntouchedTransferModal key={transferJob.id} dataset={datasetId} job={transferJob} people={
      data?.candidates ?? []}
    onClose={() => setTransferJob(null)} onTransferred={(images, job) => {
      setTransferJob(null); setNotice(`Đã chuyển ${images} ảnh sang job #${job}.`); refresh();
    }} />}
  </div>;
}
