import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState, type ReactNode } from "react";
import {
  Alert, Empty, Grid, Input, Pagination, Progress, Table, Tooltip,
} from "antd";
import {
  ApartmentOutlined, CheckCircleOutlined, PictureOutlined, SearchOutlined, StopOutlined, UndoOutlined,
} from "@ant-design/icons";
import type {
  AnnotatorImageStatistics, DatasetEngagement, PartnerMember,
} from "../api/client";
import { partnerImageTotals, partnerPerformanceRows, type PerformanceRow } from "./partner-performance-data";
import PartnerPerformanceExport from "./PartnerPerformanceExport";

export { partnerImageTotals } from "./partner-performance-data";

export function PartnerImageOverview({ items }: { items: DatasetEngagement[] }): JSX.Element {
  const totals = partnerImageTotals(items);
  if (totals === null) return <Alert type="info" showIcon message={translate("Đợt giao cũ chưa lưu đầy đủ thống kê ảnh.")} />;
  const reviewed = totals.accepted + totals.rejected;
  const percent = totals.assigned ? (reviewed / totals.assigned) * 100 : 0;
  const acceptedPercent = totals.assigned ? (totals.accepted / totals.assigned) * 100 : 0;
  return <section className="partner-image-overview" aria-label={translate("Thống kê ảnh bàn giao")}>
    <div className="partner-image-metrics" data-testid="partner-image-counts">
      {([
        ["delivered", translate("Ảnh bàn giao"), <PictureOutlined />], ["assigned", translate("Đã chia job"), <ApartmentOutlined />],
        ["accepted", translate("Được duyệt"), <CheckCircleOutlined />], ["rejected", translate("Cần sửa"), <UndoOutlined />],
        ["unlabeled", translate("Không nhãn"), <StopOutlined />],
      ] as const).map(([key, label, icon]) => <div className="partner-image-metric" key={key} data-tone={key}>
        <div className="partner-metric-heading"><span>{key === "unlabeled" ?
          <Tooltip title={translate("Ảnh đã được reviewer duyệt khi không còn nhãn; nằm trong số ảnh được duyệt.")}>{label}</Tooltip> : label}</span>
        <span className="partner-metric-icon" aria-hidden="true">{icon}</span></div>
        <strong data-testid={`partner-image-${key}`}>{totals[key].toLocaleString(intlLocale)}</strong>
      </div>)}
    </div>
    <div className="partner-review-progress">
      <div><span>{translate("Tiến độ review")}</span><strong>{reviewed.toLocaleString(intlLocale)}<span> / {totals.assigned.toLocaleString(intlLocale)}{` ${translate("ảnh")}`}</span></strong></div>
      <Progress percent={percent} success={{ percent: acceptedPercent, strokeColor: "var(--color-success)" }}
        strokeColor="var(--color-warning)" showInfo={false} size="small" aria-label={translate("Tiến độ review ảnh")} />
    </div>
    {totals.unattributed > 0 && <Alert type="info" showIcon
      message={formatMessage("{0} ảnh cũ chưa xác định được annotator tại thời điểm duyệt.", [String(totals.unattributed.toLocaleString(intlLocale))])} />}
  </section>;
}

const personMetrics = [
  ["assigned_images", "Ảnh được giao"], ["accepted_images", "Được duyệt"], ["rejected_images", "Cần sửa"],
  ["returned_images", "Từng trả sửa"], ["unlabeled_images", "Không nhãn"],
] as const;
const peoplePageSize = 15;

export function PartnerAnnotatorStatistics({
  items, members, renderActions, partnerName,
}: {
  items: DatasetEngagement[]; members: PartnerMember[]; renderActions: ((member: PartnerMember) => ReactNode) | null;
  partnerName: string;
}): JSX.Element {
  const compact = Grid.useBreakpoint().sm === false;
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const people = partnerPerformanceRows(items, members);
  const term = search.trim().toLocaleLowerCase(intlLocale);
  const rows = people.filter((member) => member.name.toLocaleLowerCase(intlLocale).includes(term));
  const currentPage = Math.min(page, Math.max(1, Math.ceil(rows.length / peoplePageSize)));
  const pagination = {
    current: currentPage, pageSize: peoplePageSize, showSizeChanger: false, hideOnSinglePage: true, onChange: setPage,
  };
  const empty = <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
    description={translate(people.length ? "Không tìm thấy thành viên" : "Chưa có thành viên")} />;
  return <section className="partner-image-performance" data-testid="partner-image-performance">
    <header className="partner-section-heading partner-performance-heading"><h2>{translate("Hiệu suất ảnh")}</h2>
      <PartnerPerformanceExport partnerName={partnerName} items={items} members={members} />
    </header>
    {people.length > 0 && <div className="partner-search-toolbar">
      <Input aria-label={translate("Tìm thành viên")} data-testid="partner-member-search" prefix={<SearchOutlined />}
        allowClear value={search} placeholder={translate("Tìm thành viên")}
        onChange={(event) => { setSearch(event.target.value); setPage(1); }} />
      <span role="status">{formatMessage("{0} thành viên", [String(rows.length)])}</span>
    </div>}
    {!compact ? <div className="partner-performance-table">
      <Table<PerformanceRow> rowKey="id" size="small" tableLayout="fixed" dataSource={rows} scroll={{ x: 820 }}
        onRow={(row) => ({ "data-testid": `partner-image-annotator-${row.id}`, "aria-label": row.name })}
        pagination={pagination} locale={{ emptyText: empty }} columns={[
          {
            title: translate("Annotator"), key: "name", width: 240, render: (_, row) => <MemberIdentity member={row} />,
          },
          ...personMetrics.map(([key, title]) => ({
            title: key === "returned_images" ? <Tooltip title={translate("Số ảnh từng bị từ chối khi người này phụ trách; một ảnh chỉ tính một lần trong mỗi job.")}>{translate(title)}</Tooltip> : translate(title),
            key,
            align: "right" as const,
            render: (_: object, row: PerformanceRow) => <span className="partner-count" data-kind={key}
              data-empty={row.statistics === null || row.statistics[key] === 0} data-testid={`partner-image-${row.id}-${key}`}>
              {imageValue(row.statistics, key)}</span>,
          })),
          ...(renderActions ? [{
            title: "",
            key: "actions",
            width: 80,
            render: (_: object, row: PerformanceRow) => renderActions(row),
          }] : []),
        ]} />
    </div> : rows.length ? <>
      <ul className="partner-performance-cards" data-testid="partner-performance-cards">
        {rows.slice((currentPage - 1) * peoplePageSize, currentPage * peoplePageSize).map((row) => <li key={row.id} data-testid={`partner-performance-card-${row.id}`}>
          <header><MemberIdentity member={row} /><div className="partner-assigned-count">
            <strong>{imageValue(row.statistics, "assigned_images")}</strong><span>{translate("ảnh giao")}</span>
          </div>{renderActions?.(row)}</header>
          <dl>{personMetrics.filter(([key]) => key !== "assigned_images").map(([key, title]) => <div key={key}>
            <dt>{translate(title)}</dt>
            <dd data-kind={key} data-empty={row.statistics === null || row.statistics[key] === 0}
              data-testid={`partner-image-card-${row.id}-${key}`}>{imageValue(row.statistics, key)}</dd>
          </div>)}</dl>
        </li>)}
      </ul>
      <Pagination {...pagination} total={rows.length} className="partner-person-pagination" />
    </> : empty}
  </section>;
}

function imageValue(statistics: AnnotatorImageStatistics | null, key: keyof AnnotatorImageStatistics): string {
  return statistics === null ? "—" : statistics[key].toLocaleString(intlLocale);
}

function MemberIdentity({ member }: { member: PartnerMember }): JSX.Element {
  return <div className="partner-member-name"><span className="partner-avatar" aria-hidden="true">{member.name.slice(0, 1).toUpperCase()}</span>
    <div className="partner-member-copy"><Tooltip title={member.name}><strong>{member.name}</strong></Tooltip>
      <small>{member.administrator ? translate("Quản trị đối tác") : member.reviewer ? translate("Reviewer") : translate("Annotator")}</small></div>
  </div>;
}
