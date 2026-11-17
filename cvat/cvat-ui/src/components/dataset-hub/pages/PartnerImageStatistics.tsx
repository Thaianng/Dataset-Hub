import type { ReactNode } from "react";
import {
  Alert, Progress, Table, Tooltip,
} from "antd";
import {
  ApartmentOutlined, CheckCircleOutlined, PictureOutlined, StopOutlined, UndoOutlined,
} from "@ant-design/icons";
import type {
  AnnotatorImageStatistics, DatasetEngagement, EngagementImageStatistics, PartnerMember,
} from "../api/client";

export function partnerImageTotals(items: DatasetEngagement[]): EngagementImageStatistics | null {
  const counts = items.map((item) => item.image_stats);
  if (counts.some((item) => item === null)) return null;
  return counts.reduce<EngagementImageStatistics>((sum, item) => ({
    delivered: sum.delivered + item!.delivered,
    assigned: sum.assigned + item!.assigned,
    accepted: sum.accepted + item!.accepted,
    rejected: sum.rejected + item!.rejected,
    unlabeled: sum.unlabeled + item!.unlabeled,
    unattributed: sum.unattributed + item!.unattributed,
  }), {
    delivered: 0, assigned: 0, accepted: 0, rejected: 0, unlabeled: 0, unattributed: 0,
  });
}

export function PartnerImageOverview({ items }: { items: DatasetEngagement[] }): JSX.Element {
  const totals = partnerImageTotals(items);
  if (totals === null) return <Alert type="info" showIcon message="Đợt giao cũ chưa lưu đầy đủ thống kê ảnh." />;
  const reviewed = totals.accepted + totals.rejected;
  const percent = totals.assigned ? (reviewed / totals.assigned) * 100 : 0;
  const acceptedPercent = totals.assigned ? (totals.accepted / totals.assigned) * 100 : 0;
  return <section className="partner-image-overview" aria-label="Thống kê ảnh bàn giao">
    <div className="partner-image-metrics" data-testid="partner-image-counts">
      {([
        ["delivered", "Ảnh bàn giao", <PictureOutlined />], ["assigned", "Đã chia job", <ApartmentOutlined />],
        ["accepted", "Được duyệt", <CheckCircleOutlined />], ["rejected", "Cần sửa", <UndoOutlined />],
        ["unlabeled", "Không nhãn", <StopOutlined />],
      ] as const).map(([key, label, icon]) => <div className="partner-image-metric" key={key} data-tone={key}>
        <div className="partner-metric-heading"><span>{key === "unlabeled" ?
          <Tooltip title="Ảnh đã được reviewer duyệt khi không còn nhãn; nằm trong số ảnh được duyệt.">{label}</Tooltip> : label}</span>
        <span className="partner-metric-icon" aria-hidden="true">{icon}</span></div>
        <strong data-testid={`partner-image-${key}`}>{totals[key].toLocaleString("vi-VN")}</strong>
      </div>)}
    </div>
    <div className="partner-review-progress">
      <div><span>Tiến độ review</span><strong>{reviewed.toLocaleString("vi-VN")}<span> / {totals.assigned.toLocaleString("vi-VN")} ảnh</span></strong></div>
      <Progress percent={percent} success={{ percent: acceptedPercent, strokeColor: "var(--color-success)" }}
        strokeColor="var(--color-warning)" showInfo={false} size="small" aria-label="Tiến độ review ảnh" />
    </div>
    {totals.unattributed > 0 && <Alert type="info" showIcon
      message={`${totals.unattributed.toLocaleString("vi-VN")} ảnh cũ chưa xác định được annotator tại thời điểm duyệt.`} />}
  </section>;
}

const personMetrics = [
  ["assigned_images", "Ảnh được giao"], ["accepted_images", "Được duyệt"], ["rejected_images", "Cần sửa"],
  ["returned_images", "Từng trả sửa"], ["unlabeled_images", "Không nhãn"],
] as const;

type PerformanceRow = PartnerMember & { statistics: AnnotatorImageStatistics | null };

export function PartnerAnnotatorStatistics({
  items, members, renderActions,
}: {
  items: DatasetEngagement[]; members: PartnerMember[]; renderActions: ((member: PartnerMember) => ReactNode) | null;
}): JSX.Element {
  const people = [...new Map([...items.flatMap((item) => item.members), ...members]
    .map((member) => [member.id, member])).values()];
  const rows: PerformanceRow[] = people.map((member) => {
    const counts = items.flatMap((item) => item.members.filter((person) => person.id === member.id)
      .map((person) => person.image_stats));
    const statistics = counts.some((count) => count === null) ? null : counts.reduce<AnnotatorImageStatistics>(
      (sum, count) => ({
        assigned_images: sum.assigned_images + count!.assigned_images,
        accepted_images: sum.accepted_images + count!.accepted_images,
        rejected_images: sum.rejected_images + count!.rejected_images,
        returned_images: sum.returned_images + count!.returned_images,
        unlabeled_images: sum.unlabeled_images + count!.unlabeled_images,
      }), {
        assigned_images: 0, accepted_images: 0, rejected_images: 0, returned_images: 0, unlabeled_images: 0,
      },
    );
    return { ...member, statistics };
  });
  return <section className="partner-image-performance" data-testid="partner-image-performance">
    <header className="partner-section-heading"><h2>Hiệu suất ảnh</h2><span className="partner-total-tag">{rows.length} thành viên</span></header>
    <div className="partner-performance-table">
      <Table<PerformanceRow> rowKey="id" size="small" tableLayout="fixed" dataSource={rows} scroll={{ x: 820 }}
        onRow={(row) => ({ "data-testid": `partner-image-annotator-${row.id}`, "aria-label": row.name })}
        pagination={{ pageSize: 15, showSizeChanger: false }} locale={{ emptyText: "Chưa có thành viên" }} columns={[
          {
            title: "Annotator", key: "name", width: 240, render: (_, row) => <MemberIdentity member={row} />,
          },
          ...personMetrics.map(([key, title]) => ({
            title: key === "returned_images" ? <Tooltip title="Số ảnh từng bị từ chối khi người này phụ trách; một ảnh chỉ tính một lần trong mỗi job.">{title}</Tooltip> : title,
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
    </div>
    <ul className="partner-performance-cards" data-testid="partner-performance-cards">
      {rows.map((row) => <li key={row.id} data-testid={`partner-performance-card-${row.id}`}>
        <header><MemberIdentity member={row} /><div className="partner-assigned-count">
          <strong>{imageValue(row.statistics, "assigned_images")}</strong><span>ảnh giao</span></div></header>
        <dl>{personMetrics.filter(([key]) => key !== "assigned_images").map(([key, title]) => <div key={key}>
          <dt>{title}</dt><dd data-kind={key} data-empty={row.statistics === null || row.statistics[key] === 0}
            data-testid={`partner-image-card-${row.id}-${key}`}>{imageValue(row.statistics, key)}</dd>
        </div>)}</dl>
        {renderActions && <footer>{renderActions(row)}</footer>}
      </li>)}
    </ul>
  </section>;
}

function imageValue(statistics: AnnotatorImageStatistics | null, key: keyof AnnotatorImageStatistics): string {
  return statistics === null ? "—" : statistics[key].toLocaleString("vi-VN");
}

function MemberIdentity({ member }: { member: PartnerMember }): JSX.Element {
  return <div className="partner-member-name"><span className="partner-avatar" aria-hidden="true">{member.name.slice(0, 1).toUpperCase()}</span>
    <div className="partner-member-copy"><Tooltip title={member.name}><strong>{member.name}</strong></Tooltip>
      <small>{member.administrator ? "Quản trị đối tác" : member.reviewer ? "Reviewer" : "Annotator"}</small></div>
  </div>;
}
