import { formatMessage, translate } from "i18n";
import { useState } from "react";
import {
  AppstoreOutlined, BookOutlined, CalendarOutlined, DeleteOutlined, FolderOpenOutlined, HistoryOutlined, KeyOutlined,
  PlusOutlined,
  ReloadOutlined,
  TeamOutlined, UserAddOutlined,
} from "@ant-design/icons";
import type { ButtonProps } from "antd";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, ConfigProvider, Empty, Form, InputNumber, Modal, Radio, Select, Skeleton, Space, Tabs, Tooltip,
  Typography,
} from "antd";
import HubQueryProvider from "../api/HubQueryProvider";
import {
  getPartnerTeam, getEngagements, createPartnerMember, provisionEngagement, type PartnerAccount, type PartnerMember,
  getEngagementLabelOptions,
} from "../api/client";
import ProvisionLabelField from "../components/ProvisionLabelField";
import PartnerGroups from "./PartnerGroups";
import EngagementWork from "./EngagementWork";
import PartnerSprints from "./PartnerSprints";
import AuditLogView from "./AuditLogView";
import PartnerAccountFields from "./PartnerAccountFields";
import DeletePartnerMemberDialog from "./DeletePartnerMemberDialog";
import ResetPartnerPasswordDialog from "./ResetPartnerPasswordDialog";
import { PartnerAnnotatorStatistics, PartnerImageOverview } from "./PartnerImageStatistics";
import { EngagementStatus } from "./PartnerStatus";
import "../styles/theme.css";
import "../index.css";
import "./partner-portal.css";

type AccountForm = PartnerAccount & { role: "annotator" | "reviewer" };
type ProvisionForm = {
  task: string; labels: string[]; target_jobs: number; split: "even" | "fixed"; images_per_job: number | null;
};
const provisionSubmit: ButtonProps & { "data-testid": string } = { "data-testid": "partner-provision-submit" };
const memberSubmit: ButtonProps & { "data-testid": string } = { "data-testid": "partner-member-submit" };

function Portal(): JSX.Element {
  const team = useQuery({ queryKey: ["partner-team"], queryFn: ({ signal }) => getPartnerTeam(signal) });
  const work = useQuery({
    queryKey: ["partner-engagements"],
    queryFn: ({ signal }) => getEngagements(signal),
    refetchInterval: (query) => (query.state.data?.items.some((item) => item.provision?.state === "queued") ? 5000 : false),
  });
  const [selected, setSelected] = useState<number | null>(null);
  const [dialog, setDialog] = useState<"member" | "provision" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<PartnerMember | null>(null);
  const [passwordTarget, setPasswordTarget] = useState<PartnerMember | null>(null);
  const [accountForm] = Form.useForm<AccountForm>();
  const [provisionForm] = Form.useForm<ProvisionForm>();
  const provisionTask: string | undefined = Form.useWatch("task", provisionForm);
  const activeItems = work.data?.items.filter((entry) => !entry.closed) ?? [];
  const firstAssigned = team.data?.role === "annotator" ? activeItems.find((entry) => entry.jobs.length > 0) : undefined;
  const item = activeItems.find((entry) => entry.id === selected) ?? firstAssigned ?? activeItems[0];
  const provisionSplit: ProvisionForm["split"] | undefined = Form.useWatch("split", provisionForm);
  const provisionJobs: number | null | undefined = Form.useWatch("target_jobs", provisionForm);
  const provisionSize: number | null | undefined = Form.useWatch("images_per_job", provisionForm);
  const pendingImages = item?.image_stats ? Math.max(0, item.image_stats.delivered - item.image_stats.assigned) : null;
  const jobCount = activeItems.reduce((count, entry) => count + entry.jobs.length, 0);
  const activeMembers = team.data?.members.filter((member) => member.active).length;
  const manage = !!team.data && team.data.role !== "annotator";
  const labels = useQuery({
    queryKey: ["engagement-label-options", item?.id, dialog === "provision", item?.provision?.state],
    queryFn: ({ signal }) => getEngagementLabelOptions(item!.id, signal),
    enabled: !!item && manage && !item.released_version,
  });
  async function refresh(): Promise<void> { await Promise.all([work.refetch(), team.refetch()]); }
  async function addMember(values: AccountForm): Promise<void> {
    setBusy(true); setError(null);
    try {
      await createPartnerMember({
        display_name: values.display_name, username: values.username, password: values.password, email: values.email || "",
      }, values.role === "reviewer");
      setDialog(null); accountForm.resetFields(); await refresh();
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  async function provision(values: ProvisionForm): Promise<void> {
    if (!item) return;
    setBusy(true); setError(null);
    try {
      await provisionEngagement(item.id, values.task, values.labels, values.target_jobs, values.split === "fixed" ? values.images_per_job : null);
      setDialog(null); await refresh();
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  const taskNames: Record<string, string> = {
    "object-detection": translate("Detection"),
    "key-information-extraction": "KIE",
    "image-text-to-text": translate("Image → Text"),
    "visual-question-answering": translate("QA"),
    "text-recognition": "OCR",
  };
  return <main className="partner-portal" data-testid="partner-portal">
    <header className="partner-portal-heading">
      <div className="partner-heading-title">
        <span className="partner-heading-icon" aria-hidden="true">{team.data?.name.slice(0, 1).toUpperCase() ?? <TeamOutlined />}</span>
        <div>
          <h1>{team.data?.name ?? translate("Không gian đối tác")}</h1>
          {team.data && <p>{team.data.role === "administrator" ? translate("Quản trị đối tác") :
            team.data.role === "reviewer" ? translate("Reviewer") : translate("Annotator")}</p>}
        </div>
      </div>
      <div className="partner-heading-actions">
        <Button icon={<ReloadOutlined />} data-testid="partner-refresh" onClick={() => { void refresh(); }}
          loading={work.isFetching || team.isFetching}>{translate("Làm mới")}</Button>
      </div>
    </header>
    {(team.error || work.error) && <Alert type="error" showIcon message={String(team.error ?? work.error)} />}
    <Tabs className="partner-main-tabs" destroyInactiveTabPane items={[
      {
        key: "work",
        label: <span className="partner-tab-label" data-testid="partner-work-tab"><FolderOpenOutlined aria-hidden="true" />
          {translate("Công việc")}{work.data && <span>{jobCount}</span>}</span>,
        children: <>
          {work.isLoading ? <div className="partner-empty"><Skeleton active title paragraph={{ rows: 3 }} /></div> : null}
          {!item && work.isSuccess && <Empty className="partner-empty" image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={translate("Chưa có dataset được giao")} />}
          {item && <>
            <div className="partner-work-heading">
              <div className="partner-work-context">
                <label htmlFor="partner-active-dataset">{translate("Dataset được giao")}</label>
                <Select id="partner-active-dataset" data-testid="partner-engagement-select" value={item.id}
                  showSearch optionFilterProp="label"
                  onChange={setSelected} options={activeItems.map((entry) => ({
                    value: entry.id, label: `${entry.dataset_name} · #${entry.id}`,
                  }))} />
                <EngagementStatus item={item} />
              </div>
              <div className="partner-work-actions">
                <Button icon={<BookOutlined />} href={`/examples/${item.dataset_id}`} target="_blank" rel="noopener"
                  data-testid="partner-example-library">{translate("Thư viện mẫu")}</Button>
                {manage && !item.released_version && <Button type="primary" icon={<PlusOutlined />} data-testid="partner-provision"
                  loading={labels.isFetching} disabled={item.provision?.state === "queued" || !labels.data || labels.isError}
                  onClick={() => {
                    setError(null); provisionForm.resetFields();
                    const previous = item.provision?.configuration;
                    provisionForm.setFieldsValue(previous ? {
                      ...previous,
                      split: previous.images_per_job ? "fixed" : "even",
                      images_per_job: previous.images_per_job ?? 10,
                    } : {
                      task: labels.data?.task_categories.find((task) => team.data?.tasks.includes(task)),
                      target_jobs: Math.max(1, item.members.length),
                      labels: [],
                      split: "even",
                      images_per_job: 10,
                    }); setDialog("provision");
                  }}>{translate("Chia job")}</Button>}
              </div>
            </div>
            {labels.error && <Alert type="error" showIcon message={String(labels.error)} />}
            <EngagementWork key={item.id} item={item} refresh={refresh} admin={false} canManage={manage} />
          </>}
        </>,
      },
      {
        key: "sprints",
        label: <span className="partner-tab-label" data-testid="partner-sprints-tab"><CalendarOutlined aria-hidden="true" />
          {translate("Sprint")}</span>,
        children: <PartnerSprints management={null} engagements={work.data?.items ?? []} />,
      },
      {
        key: "audit",
        label: <span className="partner-tab-label" data-testid="partner-audit-tab"><HistoryOutlined aria-hidden="true" />
          {translate("Nhật ký")}</span>,
        children: <AuditLogView />,
      },
      ...(manage && team.data ? [{
        key: "groups",
        label: <span className="partner-tab-label" data-testid="partner-groups-tab"><AppstoreOutlined aria-hidden="true" />
          {translate("Nhóm làm việc")}</span>,
        children: <PartnerGroups team={team.data} refresh={refresh} />,
      }] : []),
      ...(manage ? [{
        key: "team",
        label: <span className="partner-tab-label" data-testid="partner-team-tab"><TeamOutlined aria-hidden="true" />
          {translate("Đội ngũ")}
          {activeMembers !== undefined && <span>{activeMembers}</span>}</span>,
        children: <>
          <div className="partner-section-heading partner-team-heading">
            <h2>{translate("Đội ngũ")}</h2>
            {team.data?.role === "administrator" && <Button type="primary" icon={<UserAddOutlined />} data-testid="partner-add-member"
              onClick={() => { setError(null); setDialog("member"); }}>{translate("Tạo tài khoản")}</Button>}
          </div>
          {work.data && team.data && <>
            <PartnerImageOverview items={work.data.items} />
            <PartnerAnnotatorStatistics partnerName={team.data.name} items={work.data.items} members={team.data.members}
              renderActions={team.data.role === "administrator" ? (member) => (member.administrator ? null : <span
                className="partner-member-actions">
                <Tooltip title={translate("Đặt lại mật khẩu")}><Button type="text" icon={<KeyOutlined />}
                  aria-label={formatMessage("Đặt lại mật khẩu {0}", [member.name])}
                  data-testid={`partner-reset-password-${member.id}`} onClick={() => setPasswordTarget(member)} /></Tooltip>
                <Tooltip title={translate("Xóa tài khoản")}><Button type="text" danger icon={<DeleteOutlined />}
                  aria-label={formatMessage("Xóa tài khoản {0}", [member.name])} data-testid={`partner-delete-member-${member.id}`}
                  onClick={() => setDeleteTarget(member)} /></Tooltip></span>) : null} />
          </>}
        </>,
      }] : []),
    ]} />
    <DeletePartnerMemberDialog key={deleteTarget?.id ?? "closed"} member={deleteTarget}
      onClose={() => setDeleteTarget(null)} refresh={refresh} />
    <ResetPartnerPasswordDialog key={`password-${passwordTarget?.id ?? "closed"}`} member={passwordTarget}
      onClose={() => setPasswordTarget(null)} />
    <Modal rootClassName="dataset-hub-page" open={dialog === "member"} title={translate("Tạo tài khoản")}
      okText={translate("Tạo tài khoản")} cancelText={translate("Hủy")} onCancel={() => { setDialog(null); accountForm.resetFields(); }}
      onOk={() => accountForm.submit()} okButtonProps={memberSubmit} confirmLoading={busy} destroyOnClose>
      {error && <Alert type="error" showIcon message={error} />}
      <Form form={accountForm} layout="vertical" initialValues={{ role: "annotator" }} onFinish={(values: AccountForm) => { void addMember(values); }}>
        <PartnerAccountFields /><Form.Item name="role" label={translate("Vai trò")} rules={[{ required: true }]}>
          <Select data-testid="partner-member-role" options={[{ value: "annotator", label: translate("Annotator") }, { value: "reviewer", label: translate("Reviewer · có thể gán nhãn") }]} /></Form.Item>
      </Form>
    </Modal>
    <Modal rootClassName="dataset-hub-page" open={dialog === "provision"}
      title={formatMessage("Chia job · {0}", [item?.dataset_name ?? ""])} onCancel={() => setDialog(null)}
      onOk={() => provisionForm.submit()} confirmLoading={busy} destroyOnClose okText={translate("Tạo job")} cancelText={translate("Hủy")}
      okButtonProps={{ ...provisionSubmit, disabled: !labels.data || labels.isFetching || labels.isError }}>
      {error && <Alert type="error" showIcon message={error} />}
      {labels.error && <Alert type="error" showIcon message={String(labels.error)} />}
      <Form form={provisionForm} layout="vertical" onFinish={(values: ProvisionForm) => { void provision(values); }}>
        <Form.Item name="task" label={translate("Bài toán")} rules={[{ required: true }]}><Select data-testid="partner-provision-task"
          options={team.data?.tasks.map((task) => ({ value: task, label: taskNames[task] ?? task }))} /></Form.Item>
        {labels.data && <ProvisionLabelField task={provisionTask} options={labels.data} testId="partner-provision-labels" />}
        {pendingImages !== null && <Alert className="partner-provision-pending" type="info" showIcon
          data-testid="partner-provision-pending" message={formatMessage("Còn {0} ảnh chưa chia vào job", [
            pendingImages.toLocaleString("vi-VN")])} />}
        <Form.Item name="split" label={translate("Cách chia")}>
          <Radio.Group data-testid="partner-provision-split" options={[
            { value: "fixed", label: translate("Cố định số ảnh mỗi job") },
            { value: "even", label: translate("Chia đều toàn bộ ảnh còn lại") },
          ]} />
        </Form.Item>
        <Space align="start" wrap>
          <Form.Item name="target_jobs" label={translate("Số job mới")} rules={[{ required: true }]}>
            <InputNumber data-testid="partner-provision-count" min={1} max={1000} /></Form.Item>
          {provisionSplit === "fixed" && <Form.Item name="images_per_job" label={translate("Số ảnh mỗi job")}
            rules={[{ required: true }]}>
            <InputNumber data-testid="partner-provision-size" min={1} max={10000} /></Form.Item>}
        </Space>
        <Typography.Paragraph type="secondary" data-testid="partner-provision-summary">
          {provisionSplit === "fixed" ? formatMessage(
            "Tạo {0} job × {1} ảnh = {2} ảnh. Phần còn lại giữ nguyên để chia ở lần sau.",
            [String(provisionJobs ?? 0), String(provisionSize ?? 0),
              String((provisionJobs ?? 0) * (provisionSize ?? 0))],
          ) : translate("Toàn bộ ảnh còn lại được chia đều vào các job mới.")}
          {` ${translate("Các trang cùng tài liệu được giữ chung một job.")}`}
        </Typography.Paragraph>
      </Form>
    </Modal>
  </main>;
}

export default function PartnerPortal(): JSX.Element {
  return <ConfigProvider theme={{
    token: {
      colorPrimary: "#e60028",
      colorBgBase: "#fffdf8",
      colorTextBase: "#1f1e19",
      colorBorder: "rgba(31, 30, 25, 0.16)",
      borderRadius: 8,
      fontFamily: '"Be Vietnam Pro", Inter, ui-sans-serif, system-ui, sans-serif',
    },
  }}>
    <div className="dataset-hub-page partner-portal-scroll"><HubQueryProvider><Portal /></HubQueryProvider></div>
  </ConfigProvider>;
}
