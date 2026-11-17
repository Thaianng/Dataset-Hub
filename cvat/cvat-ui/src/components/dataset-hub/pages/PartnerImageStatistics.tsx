import { Alert, Table, Tooltip } from "antd";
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
  return <>
    <div className="partner-image-metrics" data-testid="partner-image-counts">
      {([
        ["delivered", "Ảnh bàn giao"], ["assigned", "Đã chia job"], ["accepted", "Được duyệt"],
        ["rejected", "Cần sửa"], ["unlabeled", "Không nhãn"],
      ] as const).map(([key, label]) => <div className="partner-image-metric" key={key} data-tone={key}>
        <span>{key === "unlabeled" ? <Tooltip title="Ảnh đã được reviewer duyệt khi không còn nhãn; nằm trong số ảnh được duyệt.">{label}</Tooltip> : label}</span>
        <strong data-testid={`partner-image-${key}`}>{totals[key].toLocaleString("vi-VN")}</strong>
      </div>)}
    </div>
    {totals.unattributed > 0 && <Alert type="info" showIcon
      message={`${totals.unattributed.toLocaleString("vi-VN")} ảnh cũ chưa xác định được annotator tại thời điểm duyệt.`} />}
  </>;
}

type PerformanceRow = PartnerMember & { statistics: AnnotatorImageStatistics | null };

export function PartnerAnnotatorStatistics({
  items, members,
}: { items: DatasetEngagement[]; members: PartnerMember[] }): JSX.Element {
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
    <h2>Hiệu suất ảnh</h2>
    <Table<PerformanceRow> rowKey="id" size="small" dataSource={rows} scroll={{ x: 820 }}
      onRow={(row) => ({ "data-testid": `partner-image-annotator-${row.id}`, "aria-label": row.name })}
      pagination={{ pageSize: 15, showSizeChanger: false }} locale={{ emptyText: "Chưa có thành viên" }} columns={[
        {
          title: "Annotator",
          key: "name",
          width: 210,
          render: (_, row) => <div className="partner-member-name"><span aria-hidden="true">{row.name.slice(0, 1).toUpperCase()}</span>
            <strong>{row.name}</strong>{row.reviewer && <small>Reviewer</small>}</div>,
        },
        ...([
          ["assigned_images", "Ảnh được giao"], ["accepted_images", "Được duyệt"], ["rejected_images", "Cần sửa"],
          ["returned_images", "Từng trả sửa"], ["unlabeled_images", "Không nhãn"],
        ] as const).map(([key, title]) => ({
          title: key === "returned_images" ? <Tooltip title="Số ảnh từng bị từ chối khi người này phụ trách; một ảnh chỉ tính một lần trong mỗi job.">{title}</Tooltip> : title,
          key,
          align: "right" as const,
          render: (_: object, row: PerformanceRow) => <span data-testid={`partner-image-${row.id}-${key}`}>
            {row.statistics === null ? "—" : row.statistics[key].toLocaleString("vi-VN")}</span>,
        })),
      ]} />
  </section>;
}
