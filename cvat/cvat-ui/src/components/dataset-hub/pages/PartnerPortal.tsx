import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { DeleteOutlined, ReloadOutlined, UserAddOutlined } from "@ant-design/icons";
import type { ButtonProps } from "antd";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, ConfigProvider, Empty, Form, InputNumber, Modal, Select, Tabs, Tooltip,
} from "antd";
import HubQueryProvider from "../api/HubQueryProvider";
import {
  getPartnerTeam, getEngagements, createPartnerMember, provisionEngagement, type PartnerAccount, type PartnerMember,
  getEngagementLabelOptions,
} from "../api/client";
import ProvisionLabelField from "../components/ProvisionLabelField";
import PartnerGroups from "./PartnerGroups";
import EngagementWork from "./EngagementWork";
import PartnerAccountFields from "./PartnerAccountFields";
import DeletePartnerMemberDialog from "./DeletePartnerMemberDialog";
import { PartnerAnnotatorStatistics, PartnerImageOverview } from "./PartnerImageStatistics";
import "../styles/theme.css";
import "../index.css";
import "./partner-portal.css";

type AccountForm = PartnerAccount & { role: "annotator" | "reviewer" };
type ProvisionForm = { task: string; labels: string[]; target_jobs: number };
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
  const [accountForm] = Form.useForm<AccountForm>();
  const [provisionForm] = Form.useForm<ProvisionForm>();
  const provisionTask: string | undefined = Form.useWatch("task", provisionForm);
  const activeItems = work.data?.items.filter((entry) => !entry.closed) ?? [];
  const item = activeItems.find((entry) => entry.id === selected) ?? activeItems[0];
  const manage = !!team.data && team.data.role !== "annotator";
  const labels = useQuery({
    queryKey: ["engagement-label-options", item?.id, dialog === "provision", item?.provision?.state],
    queryFn: ({ signal }) => getEngagementLabelOptions(item!.id, signal),
    enabled: !!item && manage,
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
      await provisionEngagement(item.id, values.task, values.labels, values.target_jobs);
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
    <header className="partner-portal-heading"><div><span className="partner-portal-eyebrow">{translate("CỔNG GÁN NHÃN")}</span>
      <h1>{team.data?.name ?? translate("Không gian đối tác")}</h1></div>
    <Button icon={<ReloadOutlined />} data-testid="partner-refresh" onClick={() => { void refresh(); }} loading={work.isFetching || team.isFetching}>{translate("Làm mới")}</Button>
    </header>
    {(team.error || work.error) && <Alert type="error" showIcon message={String(team.error ?? work.error)} />}
    <Tabs className="partner-main-tabs" destroyInactiveTabPane items={[
      {
        key: "work",
        label: <span data-testid="partner-work-tab">{formatMessage("Công việc ({0})", [String(activeItems.length)])}</span>,
        children: <>
          {!item ? <Empty description={work.isLoading ? translate("Đang tải công việc") : translate("Chưa có dataset được giao")} /> : <>
            <div className="partner-work-heading"><Form.Item label={translate("Dataset được giao")} style={{ marginBottom: 0 }}>
              <Select data-testid="partner-engagement-select" value={item.id} style={{ minWidth: 240, maxWidth: "100%" }}
                onChange={setSelected} options={activeItems.map((entry) => ({ value: entry.id, label: `${entry.dataset_name} · #${entry.id}` }))} />
            </Form.Item>
            {labels.error && <Alert type="error" showIcon message={String(labels.error)} />}
            {manage && !item.released_version && <Button type="primary" data-testid="partner-provision" disabled={item.provision?.state === "queued" || !labels.data || labels.isFetching || labels.isError}
              onClick={() => {
                setError(null); provisionForm.resetFields();
                provisionForm.setFieldsValue(item.provision?.configuration ?? {
                  task: labels.data?.task_categories.find((task) => team.data?.tasks.includes(task)),
                  target_jobs: Math.max(1, item.members.length),
                  labels: [],
                }); setDialog("provision");
              }}>{translate("Chia job")}</Button>}
            </div>
            <EngagementWork key={item.id} item={item} refresh={refresh} admin={false} canManage={manage} />
          </>}
        </>,
      },
      ...(manage && team.data ? [{
        key: "groups",
        label: <span data-testid="partner-groups-tab">{translate("Nhóm làm việc")}</span>,
        children: <PartnerGroups team={team.data} refresh={refresh} />,
      }] : []),
      ...(manage ? [{
        key: "team",
        label: <span data-testid="partner-team-tab">{translate("Đội ngũ (")}{team.data?.members.filter((member) => member.active).length ?? 0})</span>,
        children: <>
          {team.data?.role === "administrator" && <div className="partner-team-actions">
            <Button type="primary" icon={<UserAddOutlined />} data-testid="partner-add-member"
              onClick={() => { setError(null); setDialog("member"); }}>{translate("Tạo tài khoản")}</Button></div>}
          {work.data && team.data && <>
            <PartnerImageOverview items={work.data.items} />
            <PartnerAnnotatorStatistics partnerName={team.data.name} items={work.data.items} members={team.data.members}
              renderActions={team.data.role === "administrator" ? (member) => {
                const person = team.data?.members.find((entry) => entry.id === member.id);
                if (!person) return null;
                if (person.administrator) return null;
                return <Tooltip title={translate("Xóa tài khoản")}><Button type="text" danger icon={<DeleteOutlined />}
                  aria-label={formatMessage("Xóa tài khoản {0}", [String(person.name)])} data-testid={`partner-delete-member-${person.id}`}
                  onClick={() => setDeleteTarget(person)} /></Tooltip>;
              } : null} />
          </>}
        </>,
      }] : []),
    ]} />
    <DeletePartnerMemberDialog key={deleteTarget?.id ?? "closed"} member={deleteTarget}
      onClose={() => setDeleteTarget(null)} refresh={refresh} />
    <Modal open={dialog === "member"} title={translate("Tạo thành viên")} onCancel={() => { setDialog(null); accountForm.resetFields(); }}
      onOk={() => accountForm.submit()} okButtonProps={memberSubmit} confirmLoading={busy} destroyOnClose>
      {error && <Alert type="error" showIcon message={error} />}
      <Form form={accountForm} layout="vertical" initialValues={{ role: "annotator" }} onFinish={(values: AccountForm) => { void addMember(values); }}>
        <PartnerAccountFields /><Form.Item name="role" label={translate("Vai trò")} rules={[{ required: true }]}>
          <Select data-testid="partner-member-role" options={[{ value: "annotator", label: translate("Annotator") }, { value: "reviewer", label: translate("Reviewer · có thể gán nhãn") }]} /></Form.Item>
      </Form>
    </Modal>
    <Modal open={dialog === "provision"} title={formatMessage("Chia job · {0}", [String(item?.dataset_name ?? "")])} onCancel={() => setDialog(null)}
      onOk={() => provisionForm.submit()} confirmLoading={busy} destroyOnClose okText={translate("Tạo job")} cancelText={translate("Hủy")}
      okButtonProps={{ ...provisionSubmit, disabled: !labels.data || labels.isFetching || labels.isError }}>
      {error && <Alert type="error" showIcon message={error} />}
      {labels.error && <Alert type="error" showIcon message={String(labels.error)} />}
      <Form form={provisionForm} layout="vertical" onFinish={(values: ProvisionForm) => { void provision(values); }}>
        <Form.Item name="task" label={translate("Bài toán")} rules={[{ required: true }]}><Select data-testid="partner-provision-task"
          options={team.data?.tasks.map((task) => ({ value: task, label: taskNames[task] ?? task }))} /></Form.Item>
        {labels.data && <ProvisionLabelField task={provisionTask} options={labels.data} testId="partner-provision-labels" />}
        <Form.Item name="target_jobs" label={translate("Số job mới")} rules={[{ required: true }]} extra={translate("Các trang cùng tài liệu được giữ chung một job.")}>
          <InputNumber data-testid="partner-provision-count" min={1} max={1000} /></Form.Item>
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
      fontFamily: '"Be Vietnam Pro", Inter, ui-sans-serif, system-ui, sans-serif',
    },
  }}>
    <div className="dataset-hub-page partner-portal-scroll"><HubQueryProvider><Portal /></HubQueryProvider></div>
  </ConfigProvider>;
}
