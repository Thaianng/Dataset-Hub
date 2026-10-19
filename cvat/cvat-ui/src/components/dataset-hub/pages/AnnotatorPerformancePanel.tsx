import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Drawer, Empty, Pagination, Progress, Select, Skeleton, Table, Tag, Tooltip,
} from "antd";
import {
  CheckCircleOutlined, ClockCircleOutlined, DatabaseOutlined, SendOutlined, UndoOutlined,
} from "@ant-design/icons";
import { useState } from "react";
import {
  getAnnotatorAssignedJobs,
  getAnnotatorPerformance,
  type AnnotatorAssignedJob,
  type WorkforceActivity,
} from "../api/client";

function duration(milliseconds: number): string {
  const minutes = Math.floor(milliseconds / 60000);
  return minutes < 60 ? `${minutes} phút` : `${Math.floor(minutes / 60)} giờ ${minutes % 60} phút`;
}

function jobStatus(job: AnnotatorAssignedJob): { label: string; color: string } {
  if (job.state === "rejected") return { label: "Cần sửa", color: "orange" };
  if (job.stage === "acceptance" && job.state === "completed") return { label: "Đã duyệt", color: "green" };
  if (job.stage !== "annotation" || job.state === "completed") return { label: "Chờ duyệt", color: "blue" };
  if (job.state === "in progress") return { label: "Đang làm", color: "cyan" };
  return { label: "Chưa bắt đầu", color: "default" };
}

type AssignedDataset = {
  id: string;
  name: string;
  jobs: AnnotatorAssignedJob[];
};

function groupAssignedJobs(jobs: AnnotatorAssignedJob[]): AssignedDataset[] {
  return [...new Set(jobs.map((job) => job.dataset_id))].map((datasetId) => {
    const datasetJobs = jobs.filter((job) => job.dataset_id === datasetId);
    return {
      id: datasetId,
      name: datasetJobs[0].dataset_name,
      jobs: datasetJobs,
    };
  });
}

function approvalRate(row: WorkforceActivity): string {
  const reviewed = row.acceptances + row.rejections;
  return reviewed > 0 ? `${Math.round((row.acceptances / reviewed) * 100)}%` : "—";
}

function lastSeen(value: string | null): JSX.Element {
  if (!value) return <span className="annotator-muted">Chưa có log</span>;
  const date = new Date(value);
  return <span className="annotator-last-seen"><strong>{date.toLocaleDateString("vi-VN")}</strong><span>{
    date.toLocaleTimeString("vi-VN")}</span></span>;
}

export default function AnnotatorPerformancePanel(): JSX.Element {
  const [days, setDays] = useState(7);
  const [view, setView] = useState("period");
  const [selectedAnnotator, setSelectedAnnotator] = useState<WorkforceActivity | null>(null);
  const [jobsPage, setJobsPage] = useState(1);
  const query = useQuery({
    queryKey: ["hub", "annotator-performance", days],
    queryFn: () => getAnnotatorPerformance(days),
    staleTime: 30_000,
  });
  const rows = query.data?.items ?? [];
  const jobsQuery = useQuery({
    queryKey: ["hub", "annotator-assigned-jobs", selectedAnnotator?.user_id, jobsPage],
    queryFn: () => getAnnotatorAssignedJobs(selectedAnnotator!.user_id, jobsPage),
    enabled: selectedAnnotator !== null,
  });
  const assignedDatasets = groupAssignedJobs(jobsQuery.data?.items ?? []);
  const closeAssignments = (): void => {
    setSelectedAnnotator(null);
    setJobsPage(1);
  };

  return <section className="annotator-performance" aria-labelledby="annotator-performance-title">
    <Drawer
      open={selectedAnnotator !== null}
      width={720}
      data-testid="annotator-assignments-drawer"
      rootClassName="annotator-assignments-drawer"
      rootStyle={{ position: "fixed" }}
      getContainer={false}
      styles={{ mask: { backgroundColor: "rgba(15, 23, 42, 0.42)", backdropFilter: "blur(1px)" } }}
      title={<div className="annotator-drawer-title"><span>Phân công hiện tại</span><strong>{
        selectedAnnotator?.name}</strong></div>}
      extra={<Button data-testid="annotator-jobs-close" onClick={closeAssignments}>Đóng</Button>}
      destroyOnClose
      onClose={closeAssignments}
    >
      <section className="annotator-assignments" data-testid="annotator-assigned-jobs" aria-label={
        `Phân công của ${selectedAnnotator?.name ?? "annotator"}`}>
        <p className="annotator-assignments-summary">{jobsQuery.data?.total ??
           0} job trên CVAT, được nhóm theo dataset để theo dõi ngay trong Hub.</p>
        {jobsQuery.isError && <Alert type="error" showIcon message="Chưa tải được danh sách phân công" description={
          jobsQuery.error.message} />}
        {jobsQuery.isFetching ? <Skeleton active paragraph={{ rows: 4 }} /> : assignedDatasets.length === 0 ?
          <Empty description="Annotator chưa được giao job nào." /> :
          <div className="annotator-assignment-groups">
            {assignedDatasets.map((dataset) => <article className="annotator-assignment-dataset" key={dataset.id}>
              <header><span className="annotator-dataset-icon"><DatabaseOutlined /></span><div><strong>{
                dataset.name}</strong><span>{dataset.jobs.length} job trong trang này</span></div></header>
              <div className="annotator-assignment-jobs">
                {dataset.jobs.map((job) => <div className="annotator-assignment-job" key={job.id} data-testid={
                  `annotator-assigned-job-${job.id}`}>
                  <div><strong>Job #{job.id}</strong><span>{job.task_name}</span></div>
                  <span className="annotator-job-images">{job.images.toLocaleString("vi-VN")} ảnh</span>
                  <Tag color={jobStatus(job).color}>{jobStatus(job).label}</Tag>
                </div>)}
              </div>
            </article>)}
          </div>}
        {(jobsQuery.data?.total ?? 0) > 20 && <Pagination current={jobsPage} pageSize={20} total={
          jobsQuery.data?.total ?? 0} showSizeChanger={false} onChange={setJobsPage} />}
      </section>
    </Drawer>
    <header className="annotator-performance-header">
      <div>
        <h2 id="annotator-performance-title">Hiệu suất annotator</h2>
        <p>Theo dõi kết quả trên toàn bộ Dataset Hub, gồm cả job đang làm và lịch sử duyệt.</p>
      </div>
      <div className="annotator-performance-filters">
        <Select aria-label="Khoảng thời gian hiệu suất" data-testid="annotator-performance-days" value={days}
          onChange={setDays}
          options={[{ value: 1, label: "24 giờ qua" }, { value: 7, label: "7 ngày qua" }, {
            value: 30,
            label:
             "30 ngày qua",
          }]} />
        <Select aria-label="Loại thống kê hiệu suất" data-testid="annotator-performance-view" value={view} onChange=
          {setView}
        options={[{ value: "period", label: `Kết quả ${days === 1 ? "24 giờ" : `${days} ngày`}` }, {
          value:
             "current",
          label: "Khối lượng đang giao",
        }]} />
      </div>
    </header>

    <div className="annotator-performance-metrics" data-testid="annotator-performance-summary" aria-live="polite">
      {[
        { label: "Lượt gửi duyệt", value: rows.reduce((sum, row) => sum + row.submissions, 0), icon: <SendOutlined /> },
        {
          label: "Lượt được duyệt",
          value: rows.reduce((sum, row) => sum + row.acceptances, 0),
          icon:
           <CheckCircleOutlined />,
        },
        { label: "Lượt trả lại", value: rows.reduce((sum, row) => sum + row.rejections, 0), icon: <UndoOutlined /> },
        {
          label: "Thời gian hoạt động",
          value: duration(rows.reduce((sum, row) => sum + row.working_ms, 0)),
          icon:
           <ClockCircleOutlined />,
        },
      ].map((metric) => <div className="annotator-performance-metric" key={metric.label}>
        <span className="annotator-performance-icon" aria-hidden="true">{metric.icon}</span>
        <span>{metric.label}</span>
        <strong>{query.isFetching || query.isError ? "—" : metric.value}</strong>
      </div>)}
    </div>

    {query.isError && <Alert type="error" showIcon message="Chưa tải được hiệu suất annotator" description={
      query.error.message} />}
    <div className="annotator-performance-table-wrap" data-testid="annotator-performance-table-wrap">
      <Table<WorkforceActivity> rowKey="user_id" data-testid="annotator-performance-table" className=
        "annotator-performance-table"
      loading={query.isFetching} dataSource={query.isError ? [] : rows}
      pagination={{ pageSize: 20, showSizeChanger: false }} rowClassName={(row) => (row.user_id === selectedAnnotator?.user_id ? "annotator-row-selected" : "")}
      locale={{ emptyText: "Chưa có annotator hoặc hoạt động trong khoảng thời gian này." }} columns={[
        {
          title: "Annotator",
          key: "name",
          width: 190,
          render: (_, row) => <div className="annotator-name"><span
            aria-hidden="true">{row.name.slice(0, 1).toUpperCase()}</span><strong>{row.name}</strong></div>,
        },
        ...(view === "current" ? [
          {
            title: "Khối lượng",
            key: "workload",
            width: 170,
            render: (_: object, row: WorkforceActivity) => <div
              className="annotator-stat-pair"><span><strong>{row.assigned}</strong> job được giao</
                span><span><strong>{row.in_progress}</strong> đang làm</span></div>,
          },
          {
            title: "Chờ xử lý",
            key: "review",
            width: 170,
            render: (_: object, row: WorkforceActivity) => <div
              className="annotator-stat-pair"><span><strong>{row.pending}</strong> chờ duyệt</span><span
                className={row.rejected > 0 ? "annotator-warning" : ""}><strong>{row.rejected}</strong> cần sửa</
                span></div>,
          },
          {
            title: "Hoàn thành",
            key: "approved",
            width: 180,
            render: (_: object, row: WorkforceActivity) => <div
              className="annotator-approved"><span><strong>{row.approved}</strong> / {row.assigned} job</
                span><Progress size="small" showInfo={false} percent={row.assigned ? (row.approved / row.assigned) *
                 100 : 0} /></div>,
          },
        ] : [
          {
            title: "Kết quả job",
            key: "results",
            width: 210,
            render: (_: object, row: WorkforceActivity) => <div
              className="annotator-result"><span><strong>{row.submitted_jobs}</strong> gửi duyệt</
                span><span><strong>{row.accepted_jobs}</strong> được duyệt</span><span className={
                row.rejected_jobs > 0 ? "annotator-warning" : ""}><strong>{row.rejected_jobs}</strong> trả lại</
                span></div>,
          },
          {
            title: <Tooltip title="Lượt duyệt / tổng số lượt đã được kiểm tra trong kỳ">Tỷ lệ duyệt</Tooltip>,
            key: "rate",
            width: 120,
            render: (_: object, row: WorkforceActivity) => <strong className=
              "annotator-rate">{approvalRate(row)}</strong>,
          },
          {
            title: "Sản lượng",
            key: "output",
            width: 180,
            render: (_: object, row: WorkforceActivity) => <div
              className="annotator-stat-pair"><span><strong>{row.accepted_images.toLocaleString("vi-VN")}</
                strong> ảnh duyệt</span><span><strong>{row.working_ms > 0 ? (row.accepted_images / (row.working_ms /
                 3600000)).toLocaleString("vi-VN", { maximumFractionDigits: 1 }) : "—"}</strong> ảnh/giờ</span></div>,
          },
        ]),
        {
          title: "Hoạt động",
          key: "activity",
          width: 190,
          render: (_, row) => <div className=
            "annotator-stat-pair"><span><strong>{duration(row.working_ms)}</strong> hoạt động</
              span><span><strong>{row.changes.toLocaleString("vi-VN")}</strong> lần sửa nhãn</span>{
              lastSeen(row.last_seen)}</div>,
        },
        {
          title: "Phân công",
          key: "jobs",
          width: 145,
          render: (_, row) => <Button data-testid={
            `annotator-jobs-${row.user_id}`} type={row.user_id === selectedAnnotator?.user_id ? "primary" :
            "default"} onClick={() => { setSelectedAnnotator(row); setJobsPage(1); }}>Xem phân công</Button>,
        },
      ]} />
    </div>

    <p className="annotator-performance-note">{view === "period" ?
      "Kết quả theo thời gian chỉ tính các lượt gửi duyệt, được duyệt và trả lại phát sinh trong khoảng đã chọn." :
      "Khối lượng đang giao là trạng thái trực tiếp của toàn bộ job hiện vẫn đứng tên annotator, không phụ thuộc ngày giao."}</p>
    <p className=
      "annotator-performance-note">Thời gian là mức hoạt động ước tính từ CVAT. Chỉ số ảnh/giờ cần được đọc cùng độ khó của job và tỷ lệ duyệt.</p>
  </section>;
}
