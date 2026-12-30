import { useState } from "react";
import { useSelector } from "react-redux";
import type { CombinedState } from "reducers";
import type { Dayjs } from "dayjs";
import dayjs from "dayjs";
import {
  Alert, Button, DatePicker, Empty, Form, Input, Modal, Select, Skeleton, Tag, type ButtonProps,
} from "antd";
import {
  CalendarOutlined, EditOutlined, PlusOutlined, ReloadOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { formatMessage, translate } from "i18n";
import {
  createPartnerSprint, getPartnerSprints, getSprintActivity, getSprintPerformance, updatePartnerSprint,
  type AnnotationPartner, type DatasetEngagement, type PartnerSprint, type SprintPerformancePerson,
} from "../api/client";
import { WorkTimeTable, formatWorkingMinutes } from "./EngagementActivity";
import GroupedPerformance, { type PerformanceMetric } from "./PartnerGroupPerformance";
import { groupPerformance } from "./performance-groups";

const vietnamTime = "Asia/Ho_Chi_Minh";
const sprintSubmit: ButtonProps & { "data-testid": string } = { "data-testid": "sprint-submit" };
const stateLabels = {
  upcoming: "Sắp diễn ra", active: "Đang diễn ra", ended: "Đã kết thúc",
} as const;
const stateTones = { upcoming: "info", active: "success", ended: "neutral" } as const;
type SprintFields = { name: string; partner_id: number; period: [Dayjs, Dayjs]; engagement_ids: number[] };
type Management = { partners: AnnotationPartner[]; engagements: DatasetEngagement[] };

type SprintMetric = "working_ms" | "accepted" | "rejected" | "returned" | "unlabeled";
const sprintMetrics: PerformanceMetric<SprintMetric>[] = [
  { key: "working_ms", title: "Giờ làm", format: formatWorkingMinutes },
  { key: "accepted", title: "Đối tác đã duyệt", tone: "accepted" },
  { key: "rejected", title: "Cần sửa", tone: "rejected" },
  {
    key: "returned",
    title: "Từng trả sửa",
    hint: "Số ảnh bị reviewer trả sửa trong Sprint; một ảnh chỉ tính một lần trong mỗi job.",
  },
  {
    key: "unlabeled",
    title: "Không nhãn",
    hint: "Ảnh đối tác duyệt khi không còn nhãn; nằm trong số ảnh đối tác đã duyệt.",
  },
];
const sprintKeys = sprintMetrics.map((metric) => metric.key);
const roleLabels = {
  administrator: "Quản trị đối tác", reviewer: "Reviewer", annotator: "Annotator", former: "Ngoài danh sách thành viên",
} as const;

function SprintPerson({ person }: { person: { name: string; role: SprintPerformancePerson["role"] } }): JSX.Element {
  return <div className="partner-member-name"><span className="partner-avatar" aria-hidden="true">{person.name.slice(0, 1).toUpperCase()}</span>
    <div className="partner-member-copy"><strong>{person.name}</strong><small>{translate(roleLabels[person.role])}</small></div>
  </div>;
}

function SprintPerformanceSection({ item, userId }: { item: PartnerSprint; userId: number | undefined }): JSX.Element {
  const report = useQuery({
    queryKey: ["sprint-performance", userId, item.id, item.starts_on, item.ends_on],
    queryFn: ({ signal }) => getSprintPerformance(item.id, signal),
    staleTime: 30_000,
  });
  const buckets = report.data ? groupPerformance(sprintKeys, report.data.groups, report.data.people.map((row) => ({
    id: row.user_id, name: row.name, role: row.role, groupId: row.group_id, values: row,
  }))) : [];
  return <section aria-labelledby="sprint-performance-heading" data-testid="sprint-performance">
    <div className="partner-jobs-heading">
      <div>
        <h3 id="sprint-performance-heading">{translate("Hiệu suất Sprint")}</h3>
        <p className="partner-activity-note">{translate("Ảnh tính theo ngày reviewer duyệt, nhóm theo thành viên hiện tại · giờ Việt Nam (UTC+7)")}</p>
      </div>
      <Button icon={<ReloadOutlined />} aria-label={translate("Làm mới hiệu suất Sprint")}
        data-testid="sprint-refresh-performance" loading={report.isFetching}
        onClick={() => { void report.refetch(); }} />
    </div>
    {report.error ? <Alert type="error" showIcon message={translate("Chưa tải được hiệu suất Sprint")}
      description={report.error.message} /> :
      report.isLoading ? <Skeleton active title={false} paragraph={{ rows: 3 }} /> :
        <GroupedPerformance buckets={buckets} metrics={sprintMetrics} rate={{ accepted: "accepted", rejected: "rejected" }}
          renderPerson={(person) => <SprintPerson person={person} />} renderActions={null}
          testId="sprint-performance" cardPrefix="sprint-performance-card" label={translate("Hiệu suất Sprint theo nhóm")}
          empty={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Chưa có hoạt động trong Sprint")} />} />}
  </section>;
}

function SprintLog({ item, jobs, userId }: {
  item: PartnerSprint; jobs: ReadonlySet<number>; userId: number | undefined;
}): JSX.Element {
  const [page, setPage] = useState(1);
  const activity = useQuery({
    queryKey: ["sprint-activity", userId, item.id, item.starts_on, item.ends_on, page],
    queryFn: ({ signal }) => getSprintActivity(item.id, page, signal),
    staleTime: 30_000,
  });
  return <section aria-labelledby="sprint-log-heading" data-testid="sprint-log">
    <div className="partner-jobs-heading">
      <div>
        <h3 id="sprint-log-heading">{translate("Nhật ký thời gian")}</h3>
        <p className="partner-activity-note">{translate("Giờ hoạt động theo Sprint · giờ Việt Nam (UTC+7)")}</p>
      </div>
      <div className="partner-activity-actions">
        {activity.data && <div className="partner-sprint-total" data-testid="sprint-total-time">
          <span>{translate("Tổng thời gian hoạt động")}</span>
          <strong>{formatWorkingMinutes(activity.data.total_working_ms)}</strong>
        </div>}
        <Button icon={<ReloadOutlined />} aria-label={translate("Làm mới nhật ký thời gian")}
          data-testid="sprint-refresh-activity" loading={activity.isFetching}
          onClick={() => { void activity.refetch(); }} />
      </div>
    </div>
    {activity.error ? <Alert type="error" showIcon message={translate("Chưa tải được nhật ký thời gian")}
      description={activity.error.message} /> :
      <WorkTimeTable rows={activity.data?.items ?? []} total={activity.data?.total ?? 0} page={page} setPage={setPage}
        loading={activity.isFetching} visibleJobs={jobs} timeZone={vietnamTime} />}
  </section>;
}

function SprintEditor({
  management, dialog, busy, error, save, close,
}: {
  management: Management; dialog: "new" | PartnerSprint; busy: boolean; error: string | null;
  save: (values: SprintFields) => void; close: () => void;
}): JSX.Element {
  const [form] = Form.useForm<SprintFields>();
  const partner = Form.useWatch("partner_id", form);
  const eligiblePartners = new Set(management.engagements.map((row) => row.partner_id));
  const datasetOptions = management.engagements.filter((row) => row.partner_id === partner)
    .map((row) => ({ value: row.id, label: `${row.dataset_name} · #${row.id}` }));
  return <Modal rootClassName="dataset-hub-page" open
    title={translate(dialog === "new" ? "Tạo Sprint" : "Chỉnh sửa Sprint")}
    okText={translate(dialog === "new" ? "Tạo Sprint" : "Lưu thay đổi")} cancelText={translate("Hủy")}
    okButtonProps={sprintSubmit} onOk={() => form.submit()}
    onCancel={close} confirmLoading={busy}>
    {error && <Alert type="error" showIcon message={error} />}
    <Form form={form} layout="vertical" preserve={false}
      initialValues={dialog === "new" ? {} : {
        name: dialog.name,
        partner_id: dialog.partner_id,
        period: [dayjs(dialog.starts_on), dayjs(dialog.ends_on)],
        engagement_ids: dialog.engagements.map((row) => row.id),
      }} onFinish={save}>
      <Form.Item name="name" label={translate("Tên Sprint")} rules={[{ required: true, whitespace: true, max: 150 }]}>
        <Input data-testid="sprint-name" maxLength={150} />
      </Form.Item>
      <Form.Item name="partner_id" label={translate("Đối tác")} rules={[{ required: true }]}>
        <Select data-testid="sprint-partner" disabled={dialog !== "new"} onChange={() => form.setFieldValue("engagement_ids", [])}
          options={management.partners.filter((row) => row.id === partner || eligiblePartners.has(row.id))
            .map((row) => ({ value: row.id, label: row.name }))} />
      </Form.Item>
      <Form.Item name="engagement_ids" label={translate("Dataset đã giao")} rules={[{ required: true, type: "array", min: 1 }]}>
        <Select mode="multiple" data-testid="sprint-datasets" disabled={!partner} showSearch
          optionFilterProp="label" options={datasetOptions} />
      </Form.Item>
      <Form.Item name="period" label={translate("Thời gian Sprint (UTC+7)")}
        htmlFor="sprint-start-date" rules={[{ required: true }]}>
        <DatePicker.RangePicker id={{ start: "sprint-start-date", end: "sprint-end-date" }}
          format="DD/MM/YYYY" style={{ width: "100%" }} />
      </Form.Item>
    </Form>
  </Modal>;
}

export default function PartnerSprints({
  management, engagements,
}: { management: Management | null; engagements: DatasetEngagement[] }): JSX.Element {
  const queryClient = useQueryClient();
  const userId = useSelector((state: CombinedState) => state.auth.user?.id);
  const queryKey = ["partner-sprints", userId];
  const sprints = useQuery({
    queryKey, queryFn: ({ signal }) => getPartnerSprints(signal),
  });
  const [selected, setSelected] = useState<number | null>(null);
  const [dialog, setDialog] = useState<"new" | PartnerSprint | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const item = sprints.data?.find((row) => row.id === selected) ??
    sprints.data?.find((row) => row.state === "active") ?? sprints.data?.[0];
  const selectedIds = new Set(item?.engagements.map((row) => row.id));
  const visibleJobIds = new Set(engagements.filter((row) => !row.closed && selectedIds.has(row.id))
    .flatMap((row) => row.jobs.map((job) => job.id)));

  function openEditor(sprint: "new" | PartnerSprint): void {
    setError(null);
    setDialog(sprint);
  }

  async function save(values: SprintFields): Promise<void> {
    if (!dialog) return;
    setBusy(true);
    setError(null);
    try {
      const { period, ...fields } = values;
      const draft = { ...fields, starts_on: period[0].format("YYYY-MM-DD"), ends_on: period[1].format("YYYY-MM-DD") };
      const result = dialog === "new" ? await createPartnerSprint(draft) : await updatePartnerSprint(dialog.id, draft);
      setSelected(result.id);
      setDialog(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey }),
        queryClient.invalidateQueries({ queryKey: ["sprint-activity", userId, result.id] }),
        queryClient.invalidateQueries({ queryKey: ["sprint-performance", userId, result.id] }),
      ]);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }

  return <section data-testid="partner-sprints">
    <div className="partner-work-heading partner-sprint-heading">
      <div className="partner-work-context">
        <label htmlFor="partner-sprint-select">{translate("Sprint")}</label>
        <Select id="partner-sprint-select" data-testid="sprint-select" value={item?.id}
          placeholder={translate("Chọn Sprint")} loading={sprints.isLoading} showSearch optionFilterProp="label"
          onChange={setSelected} options={sprints.data?.map((row) => ({
            label: management ? `${row.name} · ${row.partner_name}` : row.name, value: row.id,
          }))} />
      </div>
      {management && <Button type="primary" icon={<PlusOutlined />} data-testid="sprint-create"
        disabled={!management.engagements.length} onClick={() => openEditor("new")}>{translate("Tạo Sprint")}</Button>}
    </div>
    {sprints.error && <Alert type="error" showIcon message={sprints.error.message}
      action={<Button onClick={() => { void sprints.refetch(); }}>{translate("Làm mới")}</Button>} />}
    {sprints.isLoading && <Skeleton active title paragraph={{ rows: 2 }} />}
    {sprints.isSuccess && !item && <Empty className="partner-empty" image={Empty.PRESENTED_IMAGE_SIMPLE}
      description={translate(management && !management.engagements.length ? "Giao dataset trước khi tạo Sprint." : "Chưa có Sprint")} />}
    {item && <>
      <div className="partner-sprint-detail">
        <div className="partner-sprint-title">
          <div>
            <div className="partner-section-heading">
              <h2>{item.name}</h2>
              <span className="partner-status" data-tone={stateTones[item.state]}>{translate(stateLabels[item.state])}</span>
            </div>
            <div className="partner-sprint-period">
              <CalendarOutlined aria-hidden="true" />
              <time dateTime={item.starts_on}>{dayjs(item.starts_on).format("DD/MM/YYYY")}</time>
              <span aria-hidden="true">–</span>
              <time dateTime={item.ends_on}>{dayjs(item.ends_on).format("DD/MM/YYYY")}</time>
              {management && <span>· {item.partner_name}</span>}
            </div>
          </div>
          {management && <Button icon={<EditOutlined />} data-testid="sprint-edit"
            onClick={() => openEditor(item)}>{translate("Chỉnh sửa")}</Button>}
        </div>
        {item.locked && <Alert type="info" showIcon data-testid="sprint-locked" message={translate("Sprint đã khoá")}
          description={item.handover ?
            formatMessage("Đối tác chỉ còn quyền xem. {0} job dở dang đã chuyển sang nghiệm thu lúc {1}. Job nghiệm thu trả lại vẫn được sửa và gửi lên lại.",
              [String(item.handover.jobs), dayjs(item.handover.at).format("HH:mm DD/MM/YYYY")]) :
            translate("Đối tác chỉ còn quyền xem. Job dở dang sẽ được chuyển sang nghiệm thu trong ít phút.")} />}
        <p>{formatMessage("{0} dataset đã giao", [String(item.engagements.length)])}</p>
        <div className="partner-sprint-datasets">{item.engagements.map((row) => <Tag key={row.id}>{row.name} · #{row.id}</Tag>)}</div>
      </div>
      <SprintPerformanceSection key={`performance:${item.id}`} item={item} userId={userId} />
      <SprintLog key={`${item.id}:${item.starts_on}:${item.ends_on}:${item.engagements.map((row) => row.id).join(",")}`}
        item={item} jobs={visibleJobIds} userId={userId} />
    </>}
    {management && dialog && <SprintEditor key={dialog === "new" ? "new" : dialog.id}
      management={management} dialog={dialog} busy={busy} error={error}
      save={(values) => { void save(values); }} close={() => { if (!busy) setDialog(null); }} />}
  </section>;
}
