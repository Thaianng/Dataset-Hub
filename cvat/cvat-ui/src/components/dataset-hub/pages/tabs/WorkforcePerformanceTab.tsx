import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Progress, Select, Table, Tag, Tooltip,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { Link } from "react-router-dom";
import {
  getWorkforcePerformance, getWorkforcePerformanceFrames, type PerformanceFrame, type PerformancePerson,
} from "../../api/client";
import { useAuthenticatedThumbnail } from "../../api/useAuthenticatedThumbnail";

type ResultFilter = "all" | PerformanceFrame["result"];

const results: Record<PerformanceFrame["result"], { label: string; color: string }> = {
  accepted: { label: translate("Đúng"), color: "green" },
  rejected: { label: translate("Sai"), color: "red" },
  pending: { label: translate("Chờ reviewer"), color: "default" },
};

export function formatDuration(milliseconds: number): string {
  const seconds = Math.round(milliseconds / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (hours > 0) return formatMessage("{0} giờ {1} phút", [String(hours), String(minutes).padStart(2, "0")]);
  if (minutes >= 10) return formatMessage("{0} phút", [String(minutes)]);
  if (minutes > 0) return formatMessage("{0} phút {1} giây", [String(minutes), String(seconds % 60).padStart(2, "0")]);
  return formatMessage("{0} giây", [String(seconds)]);
}

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString(intlLocale, { dateStyle: "short", timeStyle: "short" }) : "—";
}

function percent(part: number, whole: number): string {
  return whole ? `${Math.round((100 * part) / whole)}%` : "—";
}

function Thumbnail({ sha }: { sha: string | null }): JSX.Element {
  const thumbnail = useAuthenticatedThumbnail(sha);
  return thumbnail.src ? <img className="workforce-performance-thumb" src={thumbnail.src} alt="" /> :
    <span className="workforce-performance-thumb" aria-hidden="true" />;
}

function PersonFrames({
  datasetId, person, days, filter,
}: {
  datasetId: string; person: PerformancePerson; days: number; filter: ResultFilter;
}): JSX.Element {
  const query = useQuery({
    queryKey: ["workforce-performance-frames", datasetId, person.user_id, days],
    queryFn: ({ signal }) => getWorkforcePerformanceFrames(datasetId, person.user_id, days, signal),
    staleTime: 30_000,
  });
  const rows = (query.data ?? []).filter((row) => filter === "all" || row.result === filter);
  if (query.error) return <Alert type="error" showIcon message={query.error.message} />;
  return <Table<PerformanceFrame> size="small" loading={query.isFetching} dataSource={rows} scroll={{ x: 900 }}
    data-testid={`workforce-performance-frames-${person.user_id}`} pagination={{ pageSize: 20, hideOnSinglePage: true }}
    rowKey={(row) => `${row.job_id}:${row.frame ?? "unknown"}`}
    locale={{ emptyText: translate("Không có ảnh nào khớp bộ lọc") }} columns={[
      {
        title: translate("Ảnh"),
        width: 280,
        render: (_, row) => {
          const label = row.frame === null ? translate("Chưa xác định ảnh") :
            row.image ?? formatMessage("Frame {0}", [String(row.frame)]);
          return <span className="workforce-performance-image" title={label}><Thumbnail sha={row.content_sha256} />
            <span className="workforce-performance-name">{label.split(/[\\/]/).pop()}</span></span>;
        },
      },
      {
        title: translate("Job / frame"),
        render: (_, row) => <Link data-testid={`workforce-performance-open-${row.job_id}-${row.frame ?? "unknown"}`}
          to={`/tasks/${row.task_id}/jobs/${row.job_id}${row.frame === null ? "" : `?frame=${row.frame}`}`}>
          {row.frame === null ? `#${row.job_id}` : `#${row.job_id} · ${row.frame}`}</Link>,
      },
      {
        title: translate("Thời gian"), dataIndex: "working_ms", align: "right", sorter: (a, b) => a.working_ms - b.working_ms, render: formatDuration,
      },
      { title: translate("Làm lúc"), render: (_, row) => formatTime(row.last_seen ?? row.edited_at) },
      {
        title: translate("Kết quả"),
        render: (_, row) => <Tag color={results[row.result].color}>{results[row.result].label}</Tag>,
      },
      {
        title: translate("Lý do"),
        dataIndex: "reason",
        render: (reason: string) => <span className="workforce-performance-wrap">{reason || "—"}</span>,
      },
      { title: translate("Người duyệt"), render: (_, row) => (row.reviewer ? `${row.reviewer} · ${formatTime(row.reviewed_at)}` : "—") },
      {
        title: <Tooltip title={translate("Số lần ảnh bị trả về để sửa")}>{translate("Bị trả")}</Tooltip>,
        dataIndex: "returned",
        align: "right",
      },
    ]} />;
}

export default function WorkforcePerformanceTab({ datasetId }: { datasetId: string }): JSX.Element {
  const [days, setDays] = useState(7);
  const [people, setPeople] = useState<number[]>([]);
  const [filter, setFilter] = useState<ResultFilter>("all");
  const query = useQuery({
    queryKey: ["workforce-performance", datasetId, days],
    queryFn: ({ signal }) => getWorkforcePerformance(datasetId, days, signal),
    staleTime: 30_000,
  });
  const rows = useMemo(() => (query.data?.people ?? [])
    .filter((person) => !people.length || people.includes(person.user_id)), [query.data, people]);
  const total = query.data?.total;
  const reviewed = total ? total.accepted + total.rejected : 0;
  return <section className="workforce-performance" data-testid="workforce-performance">
    <div className="workforce-performance-filters">
      <Select data-testid="workforce-performance-days" aria-label={translate("Khoảng thời gian")} value={days} onChange={setDays}
        options={[{ value: 1, label: translate("24 giờ qua") }, { value: 7, label: translate("7 ngày qua") },
          { value: 30, label: translate("30 ngày qua") }, { value: 90, label: translate("90 ngày qua") }]} />
      <Select mode="multiple" allowClear className="workforce-performance-people" data-testid="workforce-performance-people"
        aria-label={translate("Annotator")} placeholder={translate("Tất cả annotator")} value={people} onChange={setPeople}
        optionFilterProp="label" options={(query.data?.people ?? []).map((person) => ({ value: person.user_id, label: person.name }))} />
      <Select data-testid="workforce-performance-result" aria-label={translate("Kết quả")} value={filter} onChange={setFilter}
        options={[{ value: "all", label: translate("Mọi kết quả") }, { value: "accepted", label: results.accepted.label },
          { value: "rejected", label: results.rejected.label }, { value: "pending", label: results.pending.label }]} />
      <Tooltip title={translate("Làm mới")}><Button icon={<ReloadOutlined />} aria-label={translate("Làm mới")}
        data-testid="workforce-performance-refresh" loading={query.isFetching} onClick={() => { void query.refetch(); }} /></Tooltip>
    </div>
    {query.error && <Alert type="error" showIcon message={translate("Chưa tải được hiệu suất")} description={query.error.message} />}
    {total && <dl className="workforce-performance-totals" data-testid="workforce-performance-totals">
      <div><dt>{translate("Annotator")}</dt><dd>{query.data?.people.length ?? 0}</dd></div>
      <div><dt>{translate("Tổng thời gian")}</dt><dd>{formatDuration(total.working_ms)}</dd></div>
      <div><dt>{translate("Ảnh đã làm")}</dt><dd>{total.images.toLocaleString(intlLocale)}</dd></div>
      <div><dt>{translate("Đúng")}</dt><dd className="is-good">{`${total.accepted} · ${percent(total.accepted, reviewed)}`}</dd></div>
      <div><dt>{translate("Sai")}</dt><dd className="is-bad">{`${total.rejected} · ${percent(total.rejected, reviewed)}`}</dd></div>
      <div><dt>{translate("Chờ reviewer")}</dt><dd>{total.pending}</dd></div>
      <div><dt>{translate("Trung bình mỗi ảnh")}</dt><dd>{total.ms_per_image === null ? "—" : formatDuration(total.ms_per_image)}</dd></div>
    </dl>}
    <Table<PerformancePerson> size="small" rowKey="user_id" loading={query.isFetching} dataSource={rows} scroll={{ x: 960 }}
      data-testid="workforce-performance-people-table" pagination={{ pageSize: 20, hideOnSinglePage: true }}
      expandable={{
        expandRowByClick: true,
        expandedRowRender: (person) => (
          <PersonFrames datasetId={datasetId} person={person} days={days} filter={filter} />
        ),
      }}
      locale={{ emptyText: translate("Chưa có hoạt động gán nhãn trong khoảng đã chọn") }} columns={[
        { title: translate("Annotator"), dataIndex: "name", sorter: (a, b) => a.name.localeCompare(b.name) },
        {
          title: translate("Thời gian"), dataIndex: "working_ms", align: "right", defaultSortOrder: "descend", sorter: (a, b) => a.working_ms - b.working_ms, render: formatDuration,
        },
        {
          title: translate("Ảnh"), dataIndex: "images", align: "right", sorter: (a, b) => a.images - b.images,
        },
        { title: translate("Job"), dataIndex: "jobs", align: "right" },
        { title: translate("Đúng"), dataIndex: "accepted", align: "right" },
        { title: translate("Sai"), dataIndex: "rejected", align: "right" },
        { title: translate("Chờ reviewer"), dataIndex: "pending", align: "right" },
        {
          title: <Tooltip title={translate("Đúng / (Đúng + Sai); ảnh chờ duyệt không tính")}>{translate("Tỷ lệ đúng")}</Tooltip>,
          dataIndex: "accuracy",
          sorter: (a, b) => (a.accuracy ?? -1) - (b.accuracy ?? -1),
          render: (value: number | null) => (value === null ? "—" : <Progress
            percent={Math.round(value * 100)}
            size="small"
            strokeColor={value < 0.8 ? "#d92d20" : "#16a34a"}
            status="normal"
            format={(shown) => `${shown}%`}
          />),
        },
        { title: translate("Bị trả"), dataIndex: "returned", align: "right" },
        {
          title: translate("TB / ảnh"), dataIndex: "ms_per_image", align: "right", render: (value: number | null) => (value === null ? "—" : formatDuration(value)),
        },
        { title: translate("Hoạt động cuối"), dataIndex: "last_seen", render: formatTime },
      ]} />
    <p className="workforce-performance-note">{translate("Thời gian tính từ thao tác trong CVAT khi tab đang mở, gán cho ảnh đang xem; khoảng nghỉ từ 100 giây không tính. Đúng/Sai là kết quả duyệt hiện tại của từng ảnh. Nhấn vào một annotator để xem từng ảnh.")}</p>
  </section>;
}
