import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState, type ReactNode } from "react";
import {
  Alert, Empty, Input, Progress, Tooltip,
} from "antd";
import {
  ApartmentOutlined, CheckCircleOutlined, PictureOutlined, SearchOutlined, StopOutlined, UndoOutlined,
} from "@ant-design/icons";
import type {
  AnnotatorImageStatistics, DatasetEngagement, PartnerMember,
} from "../api/client";
import { partnerGroups, partnerImageTotals, partnerPerformanceRows } from "./partner-performance-data";
import PartnerPerformanceExport from "./PartnerPerformanceExport";
import GroupedPerformance, { type PerformanceMetric } from "./PartnerGroupPerformance";
import { groupPerformance } from "./performance-groups";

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
        ["accepted", translate("Đối tác đã duyệt"), <CheckCircleOutlined />], ["rejected", translate("Cần sửa"), <UndoOutlined />],
        ["unlabeled", translate("Không nhãn"), <StopOutlined />],
      ] as const).map(([key, label, icon]) => <div className="partner-image-metric" key={key} data-tone={key}>
        <div className="partner-metric-heading"><span>{key === "unlabeled" ?
          <Tooltip title={translate("Ảnh đối tác duyệt khi không còn nhãn; nằm trong số ảnh đối tác đã duyệt.")}>{label}</Tooltip> : label}</span>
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

const personMetrics: PerformanceMetric<keyof AnnotatorImageStatistics>[] = [
  { key: "assigned_images", title: "Ảnh được giao" },
  { key: "accepted_images", title: "Đối tác đã duyệt" },
  { key: "rejected_images", title: "Cần sửa" },
  {
    key: "returned_images",
    title: "Từng trả sửa",
    hint: "Số ảnh từng bị từ chối khi người này phụ trách; một ảnh chỉ tính một lần trong mỗi job.",
  },
  { key: "unlabeled_images", title: "Không nhãn" },
];
const imageKeys = personMetrics.map((metric) => metric.key);

export function PartnerAnnotatorStatistics({
  items, members, renderActions, partnerName,
}: {
  items: DatasetEngagement[]; members: PartnerMember[]; renderActions: ((member: PartnerMember) => ReactNode) | null;
  partnerName: string;
}): JSX.Element {
  const [search, setSearch] = useState("");
  const people = partnerPerformanceRows(items, members);
  const groups = partnerGroups(items);
  const membership = new Map(groups.flatMap((group) => group.annotator_ids.map((id) => [id, group.id] as const)));
  const term = search.trim().toLocaleLowerCase(intlLocale);
  const rows = people.filter((member) => member.name.toLocaleLowerCase(intlLocale).includes(term));
  const byId = new Map(rows.map((row) => [row.id, row]));
  const buckets = groupPerformance(imageKeys, groups, rows.map((row) => ({
    id: row.id,
    name: row.name,
    groupId: membership.get(row.id) ?? null,
    values: row.statistics,
    role: row.administrator ? "administrator" as const : row.reviewer ? "reviewer" as const : "annotator" as const,
  })));
  const empty = <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
    description={translate(people.length ? "Không tìm thấy thành viên" : "Chưa có thành viên")} />;
  return <section className="partner-image-performance" data-testid="partner-image-performance">
    <header className="partner-section-heading partner-performance-heading"><h2>{translate("Hiệu suất ảnh")}</h2>
      <PartnerPerformanceExport partnerName={partnerName} items={items} members={members} />
    </header>
    {people.length > 0 && <div className="partner-search-toolbar">
      <Input aria-label={translate("Tìm thành viên")} data-testid="partner-member-search" prefix={<SearchOutlined />}
        allowClear value={search} placeholder={translate("Tìm thành viên")}
        onChange={(event) => setSearch(event.target.value)} />
      <span role="status">{formatMessage("{0} thành viên", [String(rows.length)])}</span>
    </div>}
    <GroupedPerformance buckets={buckets} metrics={personMetrics} rate={{ accepted: "accepted_images", rejected: "rejected_images" }}
      renderPerson={(person) => <MemberIdentity member={byId.get(person.id)!} />}
      renderActions={renderActions ? (person) => renderActions(byId.get(person.id)!) : null}
      testId="partner-image" cardPrefix="partner-performance-card" empty={empty} label={translate("Hiệu suất ảnh theo nhóm")} />
  </section>;
}

function MemberIdentity({ member }: { member: PartnerMember }): JSX.Element {
  return <div className="partner-member-name"><span className="partner-avatar" aria-hidden="true">{member.name.slice(0, 1).toUpperCase()}</span>
    <div className="partner-member-copy"><Tooltip title={member.name}><strong>{member.name}</strong></Tooltip>
      <small>{member.administrator ? translate("Quản trị đối tác") : member.reviewer ? translate("Reviewer") : translate("Annotator")}</small></div>
  </div>;
}
