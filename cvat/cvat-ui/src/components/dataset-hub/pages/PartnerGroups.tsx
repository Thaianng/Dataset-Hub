import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Empty, Form, Input, Modal, Select, Skeleton, Space, Tag,
} from "antd";
import {
  DeleteOutlined, EditOutlined, PlusOutlined, TeamOutlined,
} from "@ant-design/icons";
import {
  deletePartnerGroup, getPartnerGroups, savePartnerGroup, type PartnerGroup, type PartnerGroupDraft, type PartnerTeam,
} from "../api/client";

type Props = { team: PartnerTeam; refresh: () => Promise<void> };

export default function PartnerGroups({ team, refresh }: Props): JSX.Element {
  const groups = useQuery({ queryKey: ["partner-groups"], queryFn: ({ signal }) => getPartnerGroups(signal) });
  const [editing, setEditing] = useState<PartnerGroup | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form] = Form.useForm<PartnerGroupDraft>();
  const members = team.members.filter((member) => member.active);
  const names = new Map(members.map((member) => [member.id, member.name]));
  const canEdit = team.role === "administrator";
  async function save(draft: PartnerGroupDraft): Promise<void> {
    setBusy(true); setError(null);
    try {
      await savePartnerGroup(editing === "new" || editing === null ? null : editing.id, draft);
      setEditing(null); await groups.refetch(); await refresh();
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  async function remove(id: number): Promise<void> {
    setBusy(true); setError(null);
    try {
      await deletePartnerGroup(id); await groups.refetch(); await refresh();
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  function open(group: PartnerGroup | "new"): void {
    form.resetFields(); form.setFieldsValue(group === "new" ? { name: "", reviewer_ids: [], annotator_ids: [] } : group);
    setError(null); setEditing(group);
  }
  return <section className="partner-groups" data-testid="partner-groups">
    <div className="partner-section-heading partner-team-heading"><h2>{translate("Nhóm làm việc")}</h2>
      {canEdit && <Button type="primary" icon={<PlusOutlined />} data-testid="partner-group-create" onClick={() => open("new")}>{translate("Tạo nhóm")}</Button>}</div>
    {(groups.error || error) && editing === null && <Alert type="error" showIcon message={String(groups.error ?? error)} />}
    {groups.isLoading && <div className="partner-empty"><Skeleton active title paragraph={{ rows: 2 }} /></div>}
    {groups.data?.items.length === 0 ? <Empty className="partner-empty" image={Empty.PRESENTED_IMAGE_SIMPLE}
      description={translate("Chưa có nhóm làm việc")} /> :
      <div className="partner-group-grid">{groups.data?.items.map((group) => <article className="partner-group-card" key={group.id} data-testid={`partner-group-${group.id}`}>
        <header><span className="partner-avatar" aria-hidden="true"><TeamOutlined /></span><h3>{group.name}</h3>{canEdit && <Space size={0}>
          <Button type="text" aria-label={formatMessage("Sửa nhóm {0}", [group.name])} icon={<EditOutlined />} data-testid={`partner-group-edit-${group.id}`} onClick={() => open(group)} />
          <Button type="text" danger aria-label={formatMessage("Xóa nhóm {0}", [group.name])} icon={<DeleteOutlined />} disabled={busy || group.active_jobs > 0}
            onClick={() => Modal.confirm({
              title: formatMessage("Xóa nhóm {0}?", [group.name]), onOk: () => remove(group.id),
            })} />
        </Space>}</header>
        <GroupRoster label={translate("Reviewer")} people={group.reviewer_ids.map((id) => names.get(id) ?? `#${id}`)}
          empty={<Tag color="warning">{translate("Cần thêm reviewer")}</Tag>} />
        <GroupRoster label={translate("Annotator")} people={group.annotator_ids.map((id) => names.get(id) ?? `#${id}`)}
          empty={translate("Chưa có thành viên")} />
        <footer>{formatMessage("{0} job đang mở", [String(group.active_jobs)])}</footer>
      </article>)}</div>}
    <Modal rootClassName="dataset-hub-page" open={editing !== null} title={editing === "new" ? translate("Tạo nhóm làm việc") : translate("Chỉnh sửa nhóm")}
      onCancel={() => setEditing(null)} onOk={() => form.submit()} confirmLoading={busy} destroyOnClose
      okButtonProps={{ "data-testid": "partner-group-save" }} okText={translate("Lưu nhóm")} cancelText={translate("Hủy")}>
      {error && <Alert type="error" showIcon message={error} />}
      <Form form={form} layout="vertical" onFinish={(values: PartnerGroupDraft) => { void save(values); }}>
        <Form.Item name="name" label={translate("Tên nhóm")} rules={[{ required: true, whitespace: true, max: 150 }]}><Input data-testid="partner-group-name" maxLength={150} /></Form.Item>
        <Form.Item name="reviewer_ids" label={translate("Reviewer phụ trách")} rules={[{ required: true, type: "array", min: 1 }]}>
          <Select showSearch mode="multiple" data-testid="partner-group-reviewers" optionFilterProp="label" options={members.filter((member) => member.reviewer).map((member) => ({ value: member.id, label: member.name }))} /></Form.Item>
        <Form.Item name="annotator_ids" label={translate("Annotator")} rules={[{ type: "array" }]}>
          <Select showSearch mode="multiple" data-testid="partner-group-annotators" optionFilterProp="label" options={members.map((member) => ({
            value: member.id,
            label: member.name,
            disabled: groups.data?.items.some((group) => group.id !== (typeof editing === "object" ? editing?.id : null) && group.annotator_ids.includes(member.id)),
          }))} /></Form.Item>
      </Form>
    </Modal>
  </section>;
}

function GroupRoster({ label, people, empty }: {
  label: string; people: string[]; empty: React.ReactNode;
}): JSX.Element {
  return <div className="partner-group-roster">
    <small>{label} <span>{people.length}</span></small>
    {people.length ? <>
      <ul>{people.slice(0, 3).map((name) => <li key={name} title={name}>{name}</li>)}</ul>
      {people.length > 3 && <details>
        <summary>{formatMessage("Xem thêm {0} người", [String(people.length - 3)])}</summary>
        <ul>{people.slice(3).map((name) => <li key={name} title={name}>{name}</li>)}</ul>
      </details>}
    </> : <div>{empty}</div>}
  </div>;
}
