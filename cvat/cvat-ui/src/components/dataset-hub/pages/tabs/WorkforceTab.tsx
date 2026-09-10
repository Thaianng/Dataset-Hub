import { useEffect, useState } from "react";
import { Alert, Button, Empty, Modal, Progress, Select, Table, Tabs, Tag } from "antd";
import { ReloadOutlined, UserOutlined, TeamOutlined, ClockCircleOutlined, CheckCircleOutlined } from "@ant-design/icons";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import { assignWorkforceJob, getWorkforce, getWorkforceActivity, submitWorkforceJob } from "../../api/client";
import type { WorkforceActivity, WorkforceJob, WorkforcePage } from "../../api/client";
import MembersTab from "./MembersTab";
import WorkforceActivityDetail from "./WorkforceActivityDetail";
import "./workforce.css";

function jobStatus(job: WorkforceJob): { label: string; color: string } {
  if (job.state === "rejected") return { label: "Cần sửa lại", color: "red" };
  if (job.stage === "acceptance" && job.state === "completed") return { label: "Đã duyệt", color: "green" };
  if (job.stage !== "annotation" || job.state === "completed") return { label: "Chờ duyệt", color: "orange" };
  if (job.state === "in progress") return { label: "Đang làm", color: "blue" };
  return { label: job.assignee_id ? "Chưa bắt đầu" : "Chưa giao", color: "default" };
}

function duration(milliseconds: number): string {
  const minutes = Math.floor(milliseconds / 60000);
  return minutes < 60 ? `${minutes} phút` : `${Math.floor(minutes / 60)} giờ ${minutes % 60} phút`;
}

export default function WorkforceTab({ datasetId }: { datasetId: string }): JSX.Element {
  const [tab, setTab] = useState("jobs");
  const [page, setPage] = useState(1);
  const [mine, setMine] = useState(false);
  const [person, setPerson] = useState<number | null>(null);
  const [status, setStatus] = useState("all");
  const [data, setData] = useState<WorkforcePage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [days, setDays] = useState(7);
  const [activity, setActivity] = useState<WorkforceActivity[]>([]);
  const [activityError, setActivityError] = useState<string | null>(null);
  const [activityLoading, setActivityLoading] = useState(false);
  const [busy, setBusy] = useState<number | null>(null);
  const [selectedPerson, setSelectedPerson] = useState<WorkforceActivity | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true); setError(null);
    getWorkforce(datasetId, page, mine, person, status).then((result) => { if (active) setData(result); })
      .catch((reason) => { if (active) setError(String(reason)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [datasetId, page, mine, person, status, refresh]);

  useEffect(() => {
    if (tab !== "activity") return;
    let active = true;
    setActivityLoading(true); setActivityError(null);
    getWorkforceActivity(datasetId, days).then((result) => { if (active) setActivity(result.items); })
      .catch((reason) => { if (active) setActivityError(String(reason)); })
      .finally(() => { if (active) setActivityLoading(false); });
    return () => { active = false; };
  }, [datasetId, tab, days, refresh]);

  async function assign(job: number, user: number | null): Promise<void> {
    setBusy(job); setError(null);
    try { await assignWorkforceJob(datasetId, job, user); setRefresh((value) => value + 1); }
    catch (reason) { setError(String(reason)); }
    finally { setBusy(null); }
  }

  function submit(job: WorkforceJob): void {
    Modal.confirm({ title: `Gửi duyệt job #${job.id}?`, content: "Hãy Save trong màn gán nhãn trước. Job sẽ được chuyển sang chờ kiểm tra.",
      okText: "Gửi duyệt", cancelText: "Hủy", onOk: async () => {
        setBusy(job.id); setError(null);
        try { await submitWorkforceJob(datasetId, job.id); setRefresh((value) => value + 1); }
        catch (reason) { setError(String(reason)); throw reason; }
        finally { setBusy(null); }
      } });
  }

  const manager = data?.manager === true;
  return <div className="hub-workforce" data-testid="workforce-panel">
    {selectedPerson && <WorkforceActivityDetail key={selectedPerson.user_id} datasetId={datasetId} person={selectedPerson} days={days} onClose={() => setSelectedPerson(null)} />}
    <DatasetTabHeader title={manager ? "Nhân sự & phân công" : "Việc của tôi"}
      description={manager ? "Giao việc, theo dõi tiến độ và hoạt động gán nhãn." : "Các job được giao cho bạn trong dataset này."}
      actions={<Button icon={<ReloadOutlined />} loading={loading || activityLoading} data-testid="workforce-refresh" onClick={() => setRefresh((value) => value+1)}>Làm mới</Button>} />
    <Tabs activeKey={tab} onChange={(value) => { setTab(value); setRefresh((current) => current+1); }}>
      <Tabs.TabPane key="jobs" tab={<span><UserOutlined /> {manager ? "Phân công" : "Việc của tôi"}</span>}>
        <div className="workforce-metrics">
          {[{label: "Job", value: data?.total, icon: <TeamOutlined />}, {label: "Chưa giao", value: data?.unassigned, icon: <UserOutlined />},
            {label: "Chờ duyệt", value: data?.pending, icon: <ClockCircleOutlined />}, {label: "Đã duyệt", value: data?.approved, icon: <CheckCircleOutlined />}]
            .map((metric) => <div className="workforce-metric" key={metric.label}>{metric.icon}<span>{metric.label}</span><strong>{metric.value ?? "—"}</strong></div>)}
        </div>
        <div className="workforce-toolbar">
          {manager && <Select aria-label="Phạm vi công việc" data-testid="workforce-scope" value={mine ? "mine" : "all"} onChange={(value) => { setMine(value === "mine"); setPage(1); }}
            options={[{value: "all", label: "Tất cả công việc"}, {value: "mine", label: "Việc của tôi"}]} />}
          {manager && <Select aria-label="Người phụ trách" data-testid="workforce-person" value={person ?? 0} showSearch optionFilterProp="label"
            onChange={(value) => { setPerson(value || null); setPage(1); }} options={[{value: 0, label: "Tất cả người phụ trách"}, ...(data?.candidates ?? []).map((user) => ({value: user.id, label: user.name}))]} />}
          <Select aria-label="Trạng thái công việc" data-testid="workforce-status" value={status} onChange={(value) => { setStatus(value); setPage(1); }} options={[
            {value: "all", label: "Tất cả trạng thái"}, {value: "unassigned", label: "Chưa giao"}, {value: "pending", label: "Chờ duyệt"}, {value: "approved", label: "Đã duyệt"}]} />
        </div>
        {error && <Alert type="error" showIcon message={error} />}
        <Table<WorkforceJob> data-testid="workforce-jobs" rowKey="id" dataSource={error ? [] : data?.items ?? []} loading={loading}
          scroll={{x: 850}} pagination={{current: page, pageSize: 20, total: data?.total ?? 0, showSizeChanger: false, onChange: setPage}}
          locale={{emptyText: <Empty description="Chưa có job phù hợp. Tạo job gán nhãn từ tab Dữ liệu hoặc đổi bộ lọc." />}}
          columns={[
            {title: "Công việc", key: "job", render: (_, job) => <div><strong>Job #{job.id}</strong><div className="workforce-secondary">{job.task_name}</div></div>},
            {title: "Ảnh", dataIndex: "images", width: 75},
            {title: "Người phụ trách", key: "assignee", width: 210, render: (_, job) => manager ? <Select aria-label={`Giao job ${job.id}`} data-testid={`workforce-assignee-${job.id}`}
              value={job.assignee_id ?? 0} loading={busy === job.id} disabled={busy !== null || loading} style={{width: "100%"}}
              onChange={(value) => void assign(job.id, value || null)} options={[{value: 0, label: "Chưa giao"}, ...(data?.candidates ?? []).map((user) => ({value:user.id,label:user.name})),
                ...(job.assignee_id && !data?.candidates.some((user) => user.id === job.assignee_id) ? [{value:job.assignee_id,label:job.assignee_name ?? `User ${job.assignee_id}`,disabled:true}] : [])]} /> : job.assignee_name},
            {title: "Trạng thái", key: "status", render: (_, job) => <Tag color={jobStatus(job).color}>{jobStatus(job).label}</Tag>},
            {title: "", key: "actions", width: 225, render: (_, job) => <div className="workforce-actions"><Button href={`/tasks/${job.task_id}/jobs/${job.id}`} data-testid={`workforce-open-${job.id}`}>{job.stage === "annotation" ? "Mở gán nhãn" : "Mở kiểm tra"}</Button>
              {data?.can_annotate && job.stage === "annotation" && (manager || job.assignee_id === data?.current_user_id) && <Button disabled={busy !== null} data-testid={`workforce-submit-${job.id}`} onClick={() => submit(job)}>Gửi duyệt</Button>}</div>},
          ]} />
      </Tabs.TabPane>
      <Tabs.TabPane key="activity" tab={<span><ClockCircleOutlined /> {manager ? "Theo dõi" : "Hoạt động của tôi"}</span>}>
        <div className="workforce-toolbar"><Select aria-label="Khoảng thời gian" data-testid="workforce-days" value={days} onChange={setDays} options={[{value: 1,label:"24 giờ qua"},{value:7,label:"7 ngày qua"},{value:30,label:"30 ngày qua"}]} />
          <span className="workforce-secondary">Thời gian thao tác ước tính, không phải giờ chấm công. Số job phản ánh phân công hiện tại.</span></div>
        {activityError && <Alert type="error" showIcon message="Chưa tải được thống kê hoạt động" description={activityError} />}
        <Table<WorkforceActivity> rowKey="user_id" data-testid="workforce-activity" loading={activityLoading} dataSource={activityError ? [] : activity} pagination={{pageSize:20,showSizeChanger:false}} scroll={{x:900}}
          locale={{emptyText: "Chưa có phân công hoặc log hoạt động trong khoảng thời gian này."}} columns={[
            {title:"Người gán nhãn",key:"name",render:(_,row)=><Button type="link" data-testid={`workforce-person-activity-${row.user_id}`} onClick={()=>setSelectedPerson(row)}>{row.name}</Button>}, {title:"Được giao",dataIndex:"assigned"}, {title:"Đang làm",dataIndex:"in_progress"}, {title:"Chờ duyệt",dataIndex:"pending"},
            {title:"Đã duyệt",key:"approved",render:(_,personRow) => <div>{personRow.approved}/{personRow.assigned}<Progress size="small" showInfo={false} percent={personRow.assigned ? personRow.approved/personRow.assigned*100 : 0} /></div>},
            {title:"Thời gian hoạt động",key:"time",render:(_,row) => duration(row.working_ms)}, {title:"Lượt thêm/sửa/xóa nhãn",dataIndex:"changes"},
            {title:"Gần nhất",key:"last",render:(_,row) => row.last_seen ? new Date(row.last_seen).toLocaleString("vi-VN") : "Chưa có log"},
            {title:"",key:"detail",render:(_,row) => <Button data-testid={`workforce-person-jobs-${row.user_id}`} onClick={() => {setPerson(row.user_id);setMine(false);setStatus("all");setPage(1);setTab("jobs");}}>Xem job</Button>},
          ]} />
      </Tabs.TabPane>
      {manager && <Tabs.TabPane key="members" tab={<span><TeamOutlined /> Thành viên</span>}><MembersTab datasetId={datasetId} /></Tabs.TabPane>}
    </Tabs>
  </div>;
}
