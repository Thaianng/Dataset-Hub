import { useState } from "react";
import {
  Alert, Button, Checkbox, Grid, Pagination, Segmented, Table, Tag,
} from "antd";
import {
  keepPreviousData, useMutation, useQuery, useQueryClient,
} from "@tanstack/react-query";
import { intlLocale } from "i18n/language";
import { formatMessage, translate, type Message } from "i18n";
import {
  getJobAlerts, JOB_ALERT_PAGE, resolveJobAlerts, type JobAlert,
} from "../api/client";

const reasons: Record<JobAlert["reasons"][number], Message> = {
  no_activity: "Không mở job",
  few_opened: "Mở chưa tới nửa số ảnh",
  script: "Dùng script",
  ai_browser: "Dùng trình duyệt AI",
  unfocused: "Bấm khi cửa sổ không hoạt động",
  overwritten: "Ghi đè toàn bộ nhãn nhiều lần",
};
const stages: Record<JobAlert["stage"], Message> = {
  annotation: "Đang gán nhãn", validation: "Chờ đối tác duyệt", acceptance: "Chờ nghiệm thu",
};

function moment(value: string): string {
  return new Date(value).toLocaleString(intlLocale, {
    timeZone: "Asia/Ho_Chi_Minh", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

function JobCell({ alert }: { alert: JobAlert }): JSX.Element {
  return <div className="job-alert-cell">
    <a href={`/tasks/${alert.task_id}/jobs/${alert.job_id}`} target="_blank" rel="noreferrer">
      {formatMessage("Job #{0}", [String(alert.job_id)])}</a>
    <small>{alert.dataset_name}</small>
  </div>;
}

function PersonCell({ alert }: { alert: JobAlert }): JSX.Element {
  return <div className="job-alert-cell">
    <strong>{alert.name}</strong>
    <small>{formatMessage(alert.role === "annotator" ? "Nộp lúc {0}" : "Duyệt lúc {0}", [moment(alert.finished_at)])}</small>
  </div>;
}

function Signs({ alert }: { alert: JobAlert }): JSX.Element {
  return <div className="job-alert-cell">
    <span className="job-alert-reasons">{alert.reasons.map((reason) => <Tag key={reason}
      color={reason === "few_opened" ? "warning" : "error"}>{translate(reasons[reason])}</Tag>)}</span>
    <small>{formatMessage("Mở {0}/{1} ảnh · {2} thao tác", [alert.opened, alert.images, alert.actions].map(String))}</small>
    {alert.submitted_before_by && <small>
      {formatMessage("{0} từng nộp job này, nhãn có thể đã xong từ trước", [alert.submitted_before_by])}</small>}
  </div>;
}

function Status({ alert }: { alert: JobAlert }): JSX.Element {
  if (!alert.resolved_at) return <span>{translate(stages[alert.stage])}</span>;
  return <div className="job-alert-cell">
    <span>{alert.resolved_by ? formatMessage("{0} đã xem", [alert.resolved_by]) :
      translate("Tự đóng: job đã được trả sửa, nghiệm thu hoặc không thuộc diện theo dõi")}</span>
    <small>{moment(alert.resolved_at)}</small>
  </div>;
}

/** Jobs submitted or approved by a script, an AI browser or another agent. A warning only: people decide what to do. */
export default function JobAlerts(): JSX.Element | null {
  const client = useQueryClient();
  const compact = Grid.useBreakpoint().md === false;
  const [resolved, setResolved] = useState(false);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number[]>([]);
  const alerts = useQuery({
    queryKey: ["job-alerts", resolved, page],
    queryFn: ({ signal }) => getJobAlerts(resolved, page, signal),
    placeholderData: keepPreviousData,
    refetchInterval: 300_000,
  });
  const resolve = useMutation({
    mutationFn: resolveJobAlerts,
    onSuccess: () => { setSelected([]); setPage(1); },
    onSettled: () => client.invalidateQueries({ queryKey: ["job-alerts"] }),
  });
  const rows = alerts.data?.items ?? [];
  const total = alerts.data?.total ?? 0;
  const error = alerts.error ?? resolve.error;
  const show = (next: boolean): void => { setResolved(next); setPage(1); setSelected([]); };
  const toggle = (id: number): void => setSelected((ids) => (
    ids.includes(id) ? ids.filter((entry) => entry !== id) : [...ids, id]));

  return <section className="job-alerts" data-testid="job-alerts">
    <header>
      <div>
        <h3>{translate("Job bất thường")}</h3>
        <p>{translate(
          "Job có dấu hiệu dùng AI, agent hoặc script để nộp hoặc duyệt. Đây chỉ là cảnh báo, hãy mở job kiểm tra trước khi quyết định.",
        )}</p>
      </div>
      <div className="job-alerts-tools">
        {!resolved && rows.length > 0 && <Button data-testid="job-alerts-resolve" disabled={!selected.length}
          loading={resolve.isPending} onClick={() => resolve.mutate(selected)}>
          {selected.length ? formatMessage("Đánh dấu đã xem ({0})", [String(selected.length)]) : translate("Đánh dấu đã xem")}</Button>}
        <Segmented value={resolved ? "resolved" : "open"} data-testid="job-alerts-filter"
          onChange={(value) => show(value === "resolved")}
          options={[{ value: "open", label: translate("Cần xem") }, { value: "resolved", label: translate("Đã xử lý") }]} />
      </div>
    </header>
    {error && <Alert type="error" showIcon data-testid="job-alerts-error"
      message={translate("Chưa tải hoặc cập nhật được danh sách job bất thường")} description={error.message} />}
    {!alerts.isLoading && !alerts.error && !rows.length && <p data-testid="job-alerts-empty">
      {resolved ? translate("Chưa có cảnh báo nào được xử lý.") : translate("Không có job nào cần xem.")}</p>}
    {rows.length > 0 && (compact ? <ul className="audit-cards">{rows.map((alert) => <li key={alert.id}
      data-testid={`job-alert-${alert.job_id}`}>
      <header><JobCell alert={alert} />{!resolved && <Checkbox checked={selected.includes(alert.id)}
        aria-label={formatMessage("Chọn job #{0}", [String(alert.job_id)])} onChange={() => toggle(alert.id)} />}</header>
      <PersonCell alert={alert} /><Signs alert={alert} /><Status alert={alert} />
    </li>)}</ul> : <div className="partner-performance-table">
      <Table<JobAlert> rowKey="id" size="small" dataSource={rows} pagination={false} scroll={{ x: 760 }}
        onRow={(alert) => ({ "data-testid": `job-alert-${alert.job_id}` } as React.HTMLAttributes<HTMLElement>)}
        rowSelection={resolved ? undefined : {
          selectedRowKeys: selected, onChange: (keys) => setSelected(keys.map(Number)),
        }}
        columns={[
          {
            title: "Job", key: "job", width: 320, render: (_, alert) => <JobCell alert={alert} />,
          },
          {
            title: translate("Người làm"), key: "person", width: 170, render: (_, alert) => <PersonCell alert={alert} />,
          },
          { title: translate("Dấu hiệu"), key: "signs", render: (_, alert) => <Signs alert={alert} /> },
          {
            title: translate("Trạng thái"), key: "status", width: 200, render: (_, alert) => <Status alert={alert} />,
          },
        ]} />
    </div>)}
    {total > JOB_ALERT_PAGE && <div className="job-alerts-pages"><Pagination size="small" current={page} total={total} pageSize={JOB_ALERT_PAGE}
      showSizeChanger={false} onChange={(next) => { setPage(next); setSelected([]); }} /></div>}
  </section>;
}
