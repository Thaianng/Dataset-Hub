import { formatMessage, translate } from "i18n";
import { useSelector } from "react-redux";
import { CombinedState } from "reducers";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Drawer, Empty, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Tooltip,
} from "antd";
import { Link } from "react-router-dom";
import {
  ArrowRightOutlined, ExportOutlined, PlusOutlined, ReloadOutlined, TeamOutlined, UserAddOutlined,
} from "@ant-design/icons";
import {
  getAnnotationPartners, getEngagements, createPartnerAccount, createPartnerAdministrator, createEngagement,
  type AnnotationPartner, type DatasetEngagement, type PartnerAccount,
} from "../api/client";
import EngagementWork from "./EngagementWork";
import PartnerAccountFields from "./PartnerAccountFields";
import { PartnerAnnotatorStatistics, PartnerImageOverview, partnerImageTotals } from "./PartnerImageStatistics";
import "./partner-portal.css";

type PartnerDraft = PartnerAccount & { name: string; dataset: string; partner: number };

export default function PartnerManagementPage(): JSX.Element {
  const portalUrl = useSelector((state: CombinedState) => state.auth.user?.partnerPortalUrl);
  const query = useQuery({ queryKey: ["partner-engagements"], queryFn: ({ signal }) => getEngagements(signal) });
  const partners = useQuery({ queryKey: ["annotation-partners"], queryFn: ({ signal }) => getAnnotationPartners(signal) });
  const [administratorFor, setAdministratorFor] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [selectedPartner, setSelectedPartner] = useState<number | null>(null);
  const [dialog, setDialog] = useState<"partner" | "dataset" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form] = Form.useForm<PartnerDraft>();
  async function refresh(): Promise<void> { await Promise.all([query.refetch(), partners.refetch()]); }
  async function create(values: PartnerDraft): Promise<void> {
    setError(null); setBusy(true);
    try {
      if (dialog === "partner") {
        const account = {
          display_name: values.display_name,
          username: values.username,
          password: values.password,
          email: values.email || "",
        };
        if (administratorFor === null) await createPartnerAccount(values.name, account);
        else await createPartnerAdministrator(administratorFor, account);
      } else { await createEngagement(values.dataset, values.partner); }
      setDialog(null); form.resetFields(); await refresh();
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  const item = query.data?.items.find((row) => row.id === selected);
  const partner = partners.data?.find((row) => row.id === selectedPartner);
  const partnerItems = (id: number): DatasetEngagement[] => (
    query.data?.items.filter((row) => row.partner_id === id) ?? []
  );
  const imageColumns = [
    ["delivered", translate("Ảnh bàn giao")], ["accepted", translate("Được duyệt")], ["rejected", "Cần sửa"], ["unlabeled", "Không nhãn"],
  ] as const;
  return <main className="partner-portal" data-testid="partner-management">
    <header className="partner-portal-heading"><div className="partner-heading-title"><span className="partner-heading-icon" aria-hidden="true"><TeamOutlined /></span>
      <div><h1>{translate("Đối tác gán nhãn")}</h1><p>{partners.data?.length ?? "—"}{` ${translate("đối tác")} `}<span aria-hidden="true">·</span> {query.data?.items.filter((entry) => !entry.closed).length ?? "—"}{` ${translate("đợt đang thực hiện")}`}</p></div></div>
    <Space wrap className="partner-heading-actions">{portalUrl && <Button icon={<ExportOutlined />} href={portalUrl} target="_blank" rel="noopener noreferrer">{translate("Cổng đối tác")}</Button>}
      <Tooltip title={translate("Làm mới")}><Button icon={<ReloadOutlined />} aria-label={translate("Làm mới đối tác")}
        loading={query.isFetching || partners.isFetching} onClick={() => { void refresh(); }} /></Tooltip>
      <Button icon={<UserAddOutlined />} data-testid="partner-create" onClick={() => { setError(null); setAdministratorFor(null); setDialog("partner"); }}>{translate("Thêm đối tác")}</Button>
      <Button type="primary" icon={<PlusOutlined />} data-testid="engagement-create" onClick={() => { setError(null); setDialog("dataset"); }}>{translate("Giao dataset")}</Button></Space>
    </header>
    {(query.error || partners.error) && <Alert type="error" showIcon message={String(query.error ?? partners.error)} />}
    <Tabs className="partner-main-tabs" items={[{
      key: "work",
      label: <span className="partner-tab-label">{translate("Đợt giao")}<span>{query.data?.items.length ?? 0}</span></span>,
      children:
      <Table className="partner-directory-table" rowKey="id" loading={query.isLoading} dataSource={query.data?.items} scroll={{ x: 1000 }} pagination={{ pageSize: 12 }}
        locale={{ emptyText: <Empty description={translate("Chưa giao dataset cho đối tác")} /> }} columns={[
          {
            title: translate("Dataset"),
            width: 280,
            render: (_: string, row: DatasetEngagement) => <div className="partner-directory-identity">
              <Button type="link" title={row.dataset_name} data-testid={`engagement-open-${row.id}`}
                onClick={() => { setSelectedPartner(null); setSelected(row.id); }}>
                {row.dataset_name}<ArrowRightOutlined /></Button>
              <small>{translate("Đợt #")}{row.id} <span aria-hidden="true">·</span> {row.jobs.length}{` ${translate("job")}`}</small></div>,
          },
          { title: translate("Đối tác"), dataIndex: "partner_name" },
          ...imageColumns.map(([key, title]) => ({
            title,
            key,
            align: "right" as const,
            render: (_: string, row: DatasetEngagement) => <span className="partner-count" data-kind={key}
              data-empty={!row.image_stats?.[key]}>{row.image_stats?.[key].toLocaleString("vi-VN") ?? "—"}</span>,
          })),
          {
            title: translate("Trạng thái"),
            render: (_: string, row: DatasetEngagement) => <Tag color={row.released_version ? "green" : "default"}>
              {row.closed ? translate("Đã đóng") : row.released_version ? "Đã phát hành" : row.jobs.some((job) => job.stage === "acceptance" && job.state !== "completed") ? "Chờ nghiệm thu" : translate("Đang thực hiện")}</Tag>,
          },
        ]} />,
    }, {
      key: "partners",
      label: <span className="partner-tab-label">{translate("Đối tác")}<span>{partners.data?.length ?? 0}</span></span>,
      children:
      <Table className="partner-directory-table" rowKey="id" loading={partners.isLoading || query.isLoading} dataSource={partners.data}
        scroll={{ x: 940 }} pagination={{ pageSize: 12 }} columns={[
          {
            title: translate("Đối tác"),
            width: 300,
            render: (_: string, row: AnnotationPartner) => <div className="partner-directory-partner">
              <span className="partner-avatar" aria-hidden="true">{row.name.slice(0, 1).toUpperCase()}</span>
              <div className="partner-directory-identity"><Button type="link" data-testid={`partner-performance-${row.id}`}
                onClick={() => { setSelected(null); setSelectedPartner(row.id); }}>
                {row.name}<ArrowRightOutlined /></Button>
              <small>{row.members.length}{` ${translate("thành viên")} `}<span aria-hidden="true">·</span> {row.members.filter((member) => member.administrator).map((member) => member.name).join(", ") || translate("Chưa có quản trị")}</small></div></div>,
          },
          ...imageColumns.map(([key, title]) => ({
            title,
            key,
            align: "right" as const,
            render: (_: string, row: AnnotationPartner) => {
              const count = query.data ? partnerImageTotals(partnerItems(row.id))?.[key] : undefined;
              return <span className="partner-count" data-kind={key} data-empty={!count}>
                {count?.toLocaleString("vi-VN") ?? "—"}</span>;
            },
          })),
          {
            title: "",
            key: "administrator",
            render: (_: string, row: AnnotationPartner) => <Button icon={<UserAddOutlined />} data-testid={`partner-admin-${row.id}`} onClick={() => {
              setError(null); setAdministratorFor(row.id); form.setFieldsValue({ name: row.name }); setDialog("partner");
            }}>{translate("Cấp tài khoản")}</Button>,
          },
        ]} />,
    }]} />
    <Drawer rootClassName="dataset-hub-page" className="partner-detail-drawer" width="min(1100px, 100vw)" open={!!item}
      title={item?.dataset_name} onClose={() => setSelected(null)} destroyOnClose>
      {item && <>
        <div className="partner-detail-context"><Tag>{item.partner_name}</Tag><span>{translate("Đợt #")}{item.id}</span>
          <Link to={`/datasets/${item.dataset_id}`}>{`${translate("Mở dataset")} `}<ArrowRightOutlined /></Link></div>
        <EngagementWork item={item} refresh={refresh} admin canManage={false} />
      </>}
    </Drawer>
    <Drawer rootClassName="dataset-hub-page" className="partner-detail-drawer" width="min(1100px, 100vw)" open={!!partner} title={partner?.name}
      onClose={() => setSelectedPartner(null)} destroyOnClose>
      {partner && query.data && <div className="partner-statistics-detail" data-testid="partner-statistics-detail">
        <PartnerImageOverview items={partnerItems(partner.id)} />
        <Tabs items={[{
          key: "performance",
          label: translate("Hiệu suất"),
          children:
          <PartnerAnnotatorStatistics partnerName={partner.name} items={partnerItems(partner.id)}
            members={partner.members}
            renderActions={null} />,
        },
        {
          key: "datasets",
          label: formatMessage("Dataset ({0})", [String(partnerItems(partner.id).length)]),
          children:
        <Table<DatasetEngagement> className="partner-directory-table" rowKey="id" size="small" dataSource={partnerItems(partner.id)}
          scroll={{ x: 600 }} pagination={{ pageSize: 10 }} columns={[
            {
              title: translate("Dataset"),
              render: (_, row) => <Button type="link" data-testid={`partner-dataset-${row.id}`}
                onClick={() => { setSelectedPartner(null); setSelected(row.id); }}>{row.dataset_name}</Button>,
            },
            ...imageColumns.map(([key, title]) => ({
              title,
              key,
              align: "right" as const,
              render: (_: string, row: DatasetEngagement) => row.image_stats?.[key].toLocaleString("vi-VN") ?? "—",
            })),
          ]} />,
        }]} />
      </div>}
    </Drawer>
    <Modal open={dialog !== null} title={dialog === "partner" ? translate("Đối tác và tài khoản quản trị") : translate("Giao dataset")}
      onCancel={() => { setDialog(null); form.resetFields(); }}
      onOk={() => form.submit()} confirmLoading={busy} destroyOnClose>
      {error && <Alert type="error" showIcon message={error} />}
      <Form form={form} layout="vertical" preserve={false} onFinish={(values: PartnerDraft) => { void create(values); }}>
        {dialog === "partner" ? <><Form.Item name={"name"} label={translate("Tên đối tác")} rules={[{ required: true }]}><Input data-testid="partner-name" disabled={administratorFor !== null} /></Form.Item><PartnerAccountFields /></> : <>
          <Form.Item name={"partner"} label={translate("Đối tác")} rules={[{ required: true }]}><Select data-testid="engagement-partner" options={partners.data?.map((row) => ({ value: row.id, label: row.name }))} /></Form.Item>
          <Form.Item name={"dataset"} label={translate("Dataset")} rules={[{ required: true }]}><Select data-testid="engagement-dataset" showSearch optionFilterProp="label"
            options={query.data?.datasets.map((row) => ({ value: row.id, label: row.name }))} /></Form.Item>
        </>}
      </Form>
    </Modal>
  </main>;
}
