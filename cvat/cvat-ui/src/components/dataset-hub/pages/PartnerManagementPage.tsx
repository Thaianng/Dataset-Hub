import { formatMessage, translate } from "i18n";
import { intlLocale } from "i18n/language";
import { useSelector } from "react-redux";
import { CombinedState } from "reducers";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Drawer, Empty, Form, Grid, Input, Modal, Select, Space, Table, Tabs, Tag, Tooltip,
  type TableColumnsType,
} from "antd";
import { Link } from "react-router-dom";
import {
  ArrowRightOutlined, AuditOutlined, CalendarOutlined, ExportOutlined, FolderOpenOutlined, PlusOutlined, ReloadOutlined,
  DownOutlined, QuestionCircleOutlined, RightOutlined, SearchOutlined,
  TeamOutlined, UserAddOutlined,
} from "@ant-design/icons";
import {
  getAnnotationPartners, getEngagements, createPartnerAccount, createPartnerAdministrator, createEngagement,
  type AnnotationPartner, type DatasetEngagement, type PartnerAccount,
} from "../api/client";
import EngagementWork from "./EngagementWork";
import PartnerSprints from "./PartnerSprints";
import AcceptanceDesk from "./AcceptanceDesk";
import QuestionDesk, { QuestionCount } from "./QuestionDesk";
import PartnerAccountFields from "./PartnerAccountFields";
import { PartnerAnnotatorStatistics, PartnerImageOverview, partnerImageTotals } from "./PartnerImageStatistics";
import { EngagementStatus } from "./PartnerStatus";
import { acceptedJobImages } from "./job-steps";
import "./partner-portal.css";

type PartnerDraft = PartnerAccount & { name: string; dataset: string; partner: number };
const imageColumns = [
  ["delivered", "Ảnh bàn giao"], ["accepted", "Đối tác đã duyệt"], ["handed_over", "Đã nghiệm thu"],
  ["rejected", "Cần sửa"], ["unlabeled", "Không nhãn"],
] as const;
type DirectoryCounts = Record<(typeof imageColumns)[number][0], number>;

function directoryCounts(items: DatasetEngagement[]): DirectoryCounts | null {
  const totals = partnerImageTotals(items);
  return totals && { ...totals, handed_over: items.reduce((sum, item) => sum + acceptedJobImages(item.jobs), 0) };
}

function DirectoryMetrics({ stats }: { stats: DirectoryCounts | null }): JSX.Element {
  return <dl className="partner-directory-metrics">{imageColumns.map(([key, label]) => <div key={key}>
    <dt>{translate(label)}</dt><dd><span className="partner-count" data-kind={key} data-empty={!stats?.[key]}>
      {stats?.[key].toLocaleString(intlLocale) ?? "—"}
    </span></dd>
  </div>)}</dl>;
}

export default function PartnerManagementPage(): JSX.Element {
  const portalUrl = useSelector((state: CombinedState) => state.auth.user?.partnerPortalUrl);
  const query = useQuery({ queryKey: ["partner-engagements"], queryFn: ({ signal }) => getEngagements(signal) });
  const partners = useQuery({ queryKey: ["annotation-partners"], queryFn: ({ signal }) => getAnnotationPartners(signal) });
  const [administratorFor, setAdministratorFor] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [selectedPartner, setSelectedPartner] = useState<number | null>(null);
  const [mainTab, setMainTab] = useState("work");
  const [acceptanceFor, setAcceptanceFor] = useState<number | null>(null);
  const [dialog, setDialog] = useState<"partner" | "dataset" | null>(null);
  const [engagementSearch, setEngagementSearch] = useState("");
  const [partnerSearch, setPartnerSearch] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form] = Form.useForm<PartnerDraft>();
  const compact = Grid.useBreakpoint().md === false;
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
  const partner = partners.data?.find((row) => row.id === selectedPartner);
  const partnerItems = (id: number): DatasetEngagement[] => (
    query.data?.items.filter((row) => row.partner_id === id) ?? []
  );
  const workTerm = engagementSearch.trim().toLocaleLowerCase(intlLocale);
  const partnerTerm = partnerSearch.trim().toLocaleLowerCase(intlLocale);
  const matchingWork = query.data?.items.filter((row) => [row.dataset_name, row.partner_name]
    .some((name) => name.toLocaleLowerCase(intlLocale).includes(workTerm)));
  const matchingPartners = partners.data?.filter((row) => row.name.toLocaleLowerCase(intlLocale).includes(partnerTerm));

  function openEngagement(id: number): void {
    setSelectedPartner(null);
    setMainTab("work");
    setSelected((current) => (current === id ? null : id));
  }

  function datasetIdentity(row: DatasetEngagement, testId: string): JSX.Element {
    return <div className="partner-directory-identity">
      <Button type="link" title={row.dataset_name} data-testid={testId} aria-expanded={selected === row.id}
        onClick={() => openEngagement(row.id)}>
        {row.dataset_name}{selected === row.id ? <DownOutlined /> : <RightOutlined />}</Button>
      <small>{translate("Đợt #")}{row.id}
        <span aria-hidden="true">·</span>{formatMessage("{0} job", [String(row.jobs.length)])}</small>
    </div>;
  }

  function partnerIdentity(row: AnnotationPartner): JSX.Element {
    return <div className="partner-directory-partner">
      <span className="partner-avatar" aria-hidden="true">{row.name.slice(0, 1).toUpperCase()}</span>
      <div className="partner-directory-identity">
        <Button type="link" data-testid={`partner-performance-${row.id}`}
          onClick={() => { setSelected(null); setSelectedPartner(row.id); }}>
          {row.name}<ArrowRightOutlined /></Button>
        <small>{formatMessage("{0} thành viên", [String(row.members.length)])}
          <span aria-hidden="true">·</span>{row.members.filter((member) => member.administrator)
            .map((member) => member.name).join(", ") || translate("Chưa có quản trị")}</small>
      </div>
    </div>;
  }

  function accountAction(row: AnnotationPartner): JSX.Element {
    return <Button icon={<UserAddOutlined />} data-testid={`partner-admin-${row.id}`} onClick={() => {
      setError(null); setAdministratorFor(row.id); form.setFieldsValue({ name: row.name }); setDialog("partner");
    }}>{translate("Cấp tài khoản")}</Button>;
  }

  const workColumns: TableColumnsType<DatasetEngagement> = compact ? [{
    title: translate("Dataset"),
    render: (_, row) => <div className="partner-directory-compact">
      {datasetIdentity(row, `engagement-open-${row.id}`)}
      <div className="partner-directory-context"><span>{row.partner_name}</span><EngagementStatus item={row} /></div>
      <DirectoryMetrics stats={directoryCounts([row])} />
    </div>,
  }] : [
    { title: translate("Dataset"), width: 288, render: (_, row) => datasetIdentity(row, `engagement-open-${row.id}`) },
    { title: translate("Đối tác"), dataIndex: "partner_name" },
    ...imageColumns.map(([key, label]) => ({
      title: translate(label),
      key,
      align: "right" as const,
      render: (_: string, row: DatasetEngagement) => <span className="partner-count" data-kind={key}
        data-empty={!directoryCounts([row])?.[key]}>{directoryCounts([row])?.[key].toLocaleString(intlLocale) ?? "—"}</span>,
    })),
    { title: translate("Trạng thái"), render: (_, row) => <EngagementStatus item={row} /> },
  ];
  const partnerColumns: TableColumnsType<AnnotationPartner> = compact ? [{
    title: translate("Đối tác"),
    render: (_, row) => <div className="partner-directory-compact">
      {partnerIdentity(row)}
      <DirectoryMetrics stats={query.data ? directoryCounts(partnerItems(row.id)) : null} />
      {accountAction(row)}
    </div>,
  }] : [
    { title: translate("Đối tác"), width: 300, render: (_, row) => partnerIdentity(row) },
    ...imageColumns.map(([key, label]) => ({
      title: translate(label),
      key,
      align: "right" as const,
      render: (_: string, row: AnnotationPartner) => {
        const count = query.data ? directoryCounts(partnerItems(row.id))?.[key] : undefined;
        return <span className="partner-count" data-kind={key} data-empty={!count}>{count?.toLocaleString(intlLocale) ?? "—"}</span>;
      },
    })),
    {
      title: "", key: "administrator", align: "right", render: (_, row) => accountAction(row),
    },
  ];
  return <main className="partner-portal" data-testid="partner-management">
    <header className="partner-portal-heading"><div className="partner-heading-title"><span className="partner-heading-icon" aria-hidden="true"><TeamOutlined /></span>
      <div><h1>{translate("Đối tác gán nhãn")}</h1>
        {partners.data && query.data && <p>{partners.data.length}{` ${translate("đối tác")}`}<span aria-hidden="true">·</span>
          {query.data.items.filter((entry) => !entry.closed).length}{` ${translate("đợt đang thực hiện")}`}</p>}</div></div>
    <Space wrap className="partner-heading-actions">{portalUrl && <Button icon={<ExportOutlined />} href={portalUrl} target="_blank" rel="noopener noreferrer">{translate("Cổng đối tác")}</Button>}
      <Tooltip title={translate("Làm mới")}><Button icon={<ReloadOutlined />} aria-label={translate("Làm mới đối tác")}
        loading={query.isFetching || partners.isFetching} onClick={() => { void refresh(); }} /></Tooltip>
      <Button icon={<UserAddOutlined />} data-testid="partner-create" onClick={() => { setError(null); setAdministratorFor(null); setDialog("partner"); }}>{translate("Thêm đối tác")}</Button>
      <Button type="primary" icon={<PlusOutlined />} data-testid="engagement-create" onClick={() => { setError(null); setDialog("dataset"); }}>{translate("Giao dataset")}</Button></Space>
    </header>
    {(query.error || partners.error) && <Alert type="error" showIcon message={String(query.error ?? partners.error)} />}
    <Tabs className="partner-main-tabs" activeKey={mainTab} onChange={setMainTab} items={[{
      key: "work",
      label: <span className="partner-tab-label"><FolderOpenOutlined />{translate("Đợt giao")}{query.data && <span>{query.data.items.length}</span>}</span>,
      children: <>
        <div className="partner-search-toolbar">
          <Input prefix={<SearchOutlined />} aria-label={translate("Tìm dataset hoặc đối tác")} placeholder={translate("Tìm dataset hoặc đối tác")}
            data-testid="partner-engagement-search" allowClear value={engagementSearch} onChange={(event) => setEngagementSearch(event.target.value)} />
          {matchingWork && <span role="status">{formatMessage("{0} đợt giao", [String(matchingWork.length)])}</span>}
        </div>
        <Table<DatasetEngagement> className="partner-directory-table" rowKey="id" loading={query.isLoading}
          dataSource={matchingWork} columns={workColumns} scroll={compact ? undefined : { x: 860 }}
          pagination={{ pageSize: 12, hideOnSinglePage: true, showSizeChanger: false }}
          expandable={{
            expandedRowKeys: selected === null ? [] : [selected],
            showExpandColumn: false,
            expandedRowRender: (row) => <div className="partner-inline-engagement">
              <div className="partner-detail-context"><Tag>{row.partner_name}</Tag><span>{translate("Đợt #")}{row.id}</span>
                <EngagementStatus item={row} />
                <Link to={`/datasets/${row.dataset_id}`}>{`${translate("Mở dataset")} `}<ArrowRightOutlined /></Link>
                {!row.closed && <Button size="small" icon={<AuditOutlined />} data-testid="engagement-open-acceptance"
                  onClick={() => { setAcceptanceFor(row.id); setMainTab("acceptance"); }}>{translate("Mở nghiệm thu")}</Button>}</div>
              <EngagementWork item={row} refresh={refresh} admin canManage={false} />
            </div>,
          }}
          locale={{
            emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={translate(workTerm ? "Không có kết quả" : "Chưa giao dataset cho đối tác")} />,
          }} />
      </>,
    }, {
      key: "acceptance",
      label: <span className="partner-tab-label" data-testid="partner-acceptance-tab"><AuditOutlined aria-hidden="true" />
        {translate("Nghiệm thu")}</span>,
      children: <AcceptanceDesk engagements={query.data?.items ?? []} chosen={acceptanceFor}
        onChoose={setAcceptanceFor} />,
    }, {
      key: "questions",
      label: <span className="partner-tab-label" data-testid="partner-questions-tab"><QuestionCircleOutlined aria-hidden="true" />
        {translate("Câu hỏi")}<QuestionCount /></span>,
      children: <QuestionDesk />,
    }, {
      key: "sprints",
      label: <span className="partner-tab-label" data-testid="partner-sprints-tab"><CalendarOutlined aria-hidden="true" />
        {translate("Sprint")}</span>,
      children: <PartnerSprints
        management={partners.data && query.data ? { partners: partners.data, engagements: query.data.items } : null}
        engagements={query.data?.items ?? []} />,
    }, {
      key: "partners",
      label: <span className="partner-tab-label"><TeamOutlined />{translate("Đối tác")}{partners.data && <span>{partners.data.length}</span>}</span>,
      children: <>
        <div className="partner-search-toolbar">
          <Input prefix={<SearchOutlined />} aria-label={translate("Tìm đối tác")} placeholder={translate("Tìm đối tác")}
            data-testid="partner-directory-search" allowClear value={partnerSearch} onChange={(event) => setPartnerSearch(event.target.value)} />
          {matchingPartners && <span role="status">{formatMessage("{0} đối tác", [String(matchingPartners.length)])}</span>}
        </div>
        <Table<AnnotationPartner> className="partner-directory-table" rowKey="id" loading={partners.isLoading || query.isLoading}
          dataSource={matchingPartners} columns={partnerColumns} scroll={compact ? undefined : { x: 820 }}
          pagination={{ pageSize: 12, hideOnSinglePage: true, showSizeChanger: false }}
          locale={{
            emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={translate(partnerTerm ? "Không có kết quả" : "Chưa có đối tác")} />,
          }} />
      </>,
    }]} />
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
          scroll={compact ? undefined : { x: 600 }} pagination={{ pageSize: 10, hideOnSinglePage: true }} columns={[
            {
              title: translate("Dataset"),
              render: (_, row) => (compact ? <div className="partner-directory-compact">
                {datasetIdentity(row, `partner-dataset-${row.id}`)}
                <DirectoryMetrics stats={directoryCounts([row])} />
              </div> : datasetIdentity(row, `partner-dataset-${row.id}`)),
            },
            ...(compact ? [] : imageColumns.map(([key, label]) => ({
              title: translate(label),
              key,
              align: "right" as const,
              render: (_: string, row: DatasetEngagement) => directoryCounts([row])?.[key].toLocaleString(intlLocale) ?? "—",
            }))),
          ]} />,
        }]} />
      </div>}
    </Drawer>
    <Modal rootClassName="dataset-hub-page" open={dialog !== null}
      title={translate(dialog !== "partner" ? "Giao dataset" : administratorFor === null ? "Đối tác và tài khoản quản trị" : "Cấp tài khoản")}
      okText={translate(dialog !== "partner" ? "Giao dataset" : administratorFor === null ? "Thêm đối tác" : "Cấp tài khoản")}
      cancelText={translate("Hủy")}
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
