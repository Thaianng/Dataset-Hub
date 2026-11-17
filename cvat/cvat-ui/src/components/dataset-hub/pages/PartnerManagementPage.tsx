import { useSelector } from "react-redux";
import { CombinedState } from "reducers";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Drawer, Empty, Form, Input, Modal, Select, Space, Table, Tabs, Tag,
} from "antd";
import { Link } from "react-router-dom";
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
    ["delivered", "Ảnh bàn giao"], ["accepted", "Được duyệt"], ["rejected", "Cần sửa"], ["unlabeled", "Không nhãn"],
  ] as const;
  return <main className="partner-portal" data-testid="partner-management">
    <header className="partner-portal-heading"><div><h1>Đối tác gán nhãn</h1><p>Giao dataset · Theo dõi · Nghiệm thu</p></div>
      <Space wrap>{portalUrl && <Button href={portalUrl} target="_blank" rel="noopener noreferrer">Cổng đối tác ↗</Button>}<Button onClick={() => { void refresh(); }}>Làm mới</Button>
        <Button data-testid="partner-create" onClick={() => { setError(null); setAdministratorFor(null); setDialog("partner"); }}>Thêm đối tác</Button>
        <Button type="primary" data-testid="engagement-create" onClick={() => { setError(null); setDialog("dataset"); }}>Giao dataset</Button></Space>
    </header>
    {(query.error || partners.error) && <Alert type="error" showIcon message={String(query.error ?? partners.error)} />}
    <Tabs items={[{
      key: "work",
      label: `Đợt giao (${query.data?.items.length ?? 0})`,
      children:
      <Table rowKey="id" loading={query.isLoading} dataSource={query.data?.items} scroll={{ x: 1080 }} pagination={{ pageSize: 12 }}
        locale={{ emptyText: <Empty description="Chưa giao dataset cho đối tác" /> }} columns={[
          {
            title: "Dataset",
            render: (_: string, row: DatasetEngagement) => <Button type="link" data-testid={`engagement-open-${row.id}`}
              onClick={() => { setSelectedPartner(null); setSelected(row.id); }}>{row.dataset_name}</Button>,
          },
          { title: "Đối tác", dataIndex: "partner_name" },
          { title: "Job", render: (_: string, row: DatasetEngagement) => row.jobs.length },
          ...imageColumns.map(([key, title]) => ({
            title,
            key,
            align: "right" as const,
            render: (_: string, row: DatasetEngagement) => row.image_stats?.[key].toLocaleString("vi-VN") ?? "—",
          })),
          {
            title: "Trạng thái",
            render: (_: string, row: DatasetEngagement) => <Tag color={row.released_version ? "green" : "default"}>
              {row.closed ? "Đã đóng" : row.released_version ? "Đã phát hành" : row.jobs.some((job) => job.stage === "acceptance" && job.state !== "completed") ? "Chờ nghiệm thu" : "Đang thực hiện"}</Tag>,
          },
        ]} />,
    }, {
      key: "partners",
      label: `Đối tác (${partners.data?.length ?? 0})`,
      children:
      <Table rowKey="id" loading={partners.isLoading || query.isLoading} dataSource={partners.data}
        scroll={{ x: 1180 }} pagination={{ pageSize: 12 }} columns={[
          { title: "Đối tác", dataIndex: "name" },
          { title: "Quản trị viên", render: (_: string, row: AnnotationPartner) => row.members.filter((member) => member.administrator).map((member) => member.name).join(", ") || "Chưa cấp tài khoản quản trị" },
          { title: "Thành viên", render: (_: string, row: AnnotationPartner) => row.members.length },
          ...imageColumns.map(([key, title]) => ({
            title,
            key,
            align: "right" as const,
            render: (_: string, row: AnnotationPartner) => (query.data ?
              partnerImageTotals(partnerItems(row.id))?.[key].toLocaleString("vi-VN") ?? "—" : "—"),
          })),
          {
            title: "Hiệu suất",
            key: "performance",
            render: (_: string, row: AnnotationPartner) => <Button data-testid={`partner-performance-${row.id}`}
              onClick={() => { setSelected(null); setSelectedPartner(row.id); }}>Xem thống kê</Button>,
          },
          {
            title: "",
            key: "administrator",
            render: (_: string, row: AnnotationPartner) => <Button data-testid={`partner-admin-${row.id}`} onClick={() => {
              setError(null); setAdministratorFor(row.id); form.setFieldsValue({ name: row.name }); setDialog("partner");
            }}>Cấp tài khoản quản trị</Button>,
          },
        ]} />,
    }]} />
    <Drawer rootClassName="dataset-hub-page" width="min(1100px, 96vw)" open={!!item}
      title={item?.dataset_name} onClose={() => setSelected(null)} destroyOnClose>
      {item && <>
        <p>{item.partner_name} · Đợt #{item.id} · <Link to={`/datasets/${item.dataset_id}`}>Mở dataset</Link></p>
        <EngagementWork item={item} refresh={refresh} admin canManage={false} />
      </>}
    </Drawer>
    <Drawer rootClassName="dataset-hub-page" width="min(1100px, 96vw)" open={!!partner} title={partner?.name}
      onClose={() => setSelectedPartner(null)} destroyOnClose>
      {partner && query.data && <div className="partner-statistics-detail" data-testid="partner-statistics-detail">
        <PartnerImageOverview items={partnerItems(partner.id)} />
        <PartnerAnnotatorStatistics items={partnerItems(partner.id)} members={partner.members} />
        <h2>Dataset bàn giao</h2>
        <Table<DatasetEngagement> rowKey="id" size="small" dataSource={partnerItems(partner.id)}
          scroll={{ x: 600 }} pagination={{ pageSize: 10 }} columns={[
            {
              title: "Dataset",
              render: (_, row) => <Button type="link" data-testid={`partner-dataset-${row.id}`}
                onClick={() => { setSelectedPartner(null); setSelected(row.id); }}>{row.dataset_name}</Button>,
            },
            ...imageColumns.map(([key, title]) => ({
              title,
              key,
              align: "right" as const,
              render: (_: string, row: DatasetEngagement) => row.image_stats?.[key].toLocaleString("vi-VN") ?? "—",
            })),
          ]} />
      </div>}
    </Drawer>
    <Modal open={dialog !== null} title={dialog === "partner" ? "Đối tác và tài khoản quản trị" : "Giao dataset"}
      onCancel={() => { setDialog(null); form.resetFields(); }}
      onOk={() => form.submit()} confirmLoading={busy} destroyOnClose>
      {error && <Alert type="error" showIcon message={error} />}
      <Form form={form} layout="vertical" preserve={false} onFinish={(values: PartnerDraft) => { void create(values); }}>
        {dialog === "partner" ? <><Form.Item name="name" label="Tên đối tác" rules={[{ required: true }]}><Input data-testid="partner-name" disabled={administratorFor !== null} /></Form.Item><PartnerAccountFields /></> : <>
          <Form.Item name="partner" label="Đối tác" rules={[{ required: true }]}><Select data-testid="engagement-partner" options={partners.data?.map((row) => ({ value: row.id, label: row.name }))} /></Form.Item>
          <Form.Item name="dataset" label="Dataset" rules={[{ required: true }]}><Select data-testid="engagement-dataset" showSearch optionFilterProp="label"
            options={query.data?.datasets.map((row) => ({ value: row.id, label: row.name }))} /></Form.Item>
        </>}
      </Form>
    </Modal>
  </main>;
}
