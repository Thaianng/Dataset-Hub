import { formatMessage } from "i18n";
import {
  getEngagementActivity, getEngagements, type AnnotatorImageStatistics, type DatasetEngagement,
  type EngagementImageStatistics, type EngagementWorkTime, type PartnerGroup, type PartnerMember,
} from "../api/client";

export type PerformanceRow = PartnerMember & { statistics: AnnotatorImageStatistics | null };
export type ActivityPerson = {
  id: number; name: string; stages: Record<EngagementWorkTime["stage"], number>; total: number; lastSeen: string;
};
export type PartnerPerformanceReport = {
  partnerName: string; generatedAt: Date; days: number; items: DatasetEngagement[];
  people: PerformanceRow[]; activity: ActivityPerson[]; groups: PartnerGroup[];
};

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

/** Current partner groups; open engagements carry the live roster, closed ones a saved copy. */
export function partnerGroups(items: DatasetEngagement[]): PartnerGroup[] {
  const groups = new Map<number, PartnerGroup>();
  for (const item of [...items].sort((first, second) => Number(second.closed) - Number(first.closed))) {
    for (const group of item.groups) groups.set(group.id, group);
  }
  return [...groups.values()].sort((first, second) => first.name.localeCompare(second.name) || first.id - second.id);
}

export function partnerPerformanceRows(items: DatasetEngagement[], members: PartnerMember[]): PerformanceRow[] {
  const people = [...new Map([...items.flatMap((item) => item.members), ...members]
    .map((member) => [member.id, member])).values()];
  return people.map((member) => {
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
}

async function readActivity(id: number, days: number, signal: AbortSignal): Promise<EngagementWorkTime[]> {
  const first = await getEngagementActivity(id, days, 1, signal);
  const pages = Math.ceil(first.total / 20);
  if (pages > 10000) throw new Error(formatMessage("Đợt #{0} vượt giới hạn xuất nhật ký thời gian.", [String(id)]));
  const rows = [...first.items];
  for (let page = 2; page <= pages; page++) {
    const result = await getEngagementActivity(id, days, page, signal);
    if (result.total !== first.total) throw new Error(formatMessage("Nhật ký đợt #{0} đang thay đổi. Hãy xuất lại báo cáo.", [String(id)]));
    rows.push(...result.items);
  }
  const distinct = new Set(rows.map((row) => `${row.user_id}:${row.job_id}:${row.stage}`));
  if (distinct.size !== first.total || distinct.size !== rows.length) {
    throw new Error(formatMessage("Nhật ký đợt #{0} thay đổi trong lúc tải. Hãy xuất lại để tránh số liệu trùng hoặc thiếu.", [String(id)]));
  }
  return rows;
}

function activityPeople(rows: EngagementWorkTime[]): ActivityPerson[] {
  const people = new Map<number, ActivityPerson>();
  for (const row of rows) {
    const previous = people.get(row.user_id) ?? {
      id: row.user_id,
      name: row.name,
      total: 0,
      lastSeen: row.last_seen,
      stages: {
        annotation: 0, validation: 0, acceptance: 0, unclassified: 0,
      },
    };
    people.set(row.user_id, {
      ...previous,
      name: new Date(row.last_seen) > new Date(previous.lastSeen) ? row.name : previous.name,
      stages: { ...previous.stages, [row.stage]: previous.stages[row.stage] + row.working_ms },
      total: previous.total + row.working_ms,
      lastSeen: new Date(row.last_seen) > new Date(previous.lastSeen) ? row.last_seen : previous.lastSeen,
    });
  }
  return [...people.values()].sort((first, second) => second.total - first.total || first.id - second.id);
}

export async function collectPartnerPerformance(
  partnerName: string, requested: DatasetEngagement[], members: PartnerMember[], days: number, signal: AbortSignal,
): Promise<PartnerPerformanceReport> {
  const fresh = await getEngagements(signal);
  const items = requested.map((item) => {
    const found = fresh.items.find((entry) => entry.id === item.id && entry.partner_id === item.partner_id);
    if (!found) throw new Error(formatMessage("Đợt #{0} không còn trong phạm vi truy cập. Làm mới trang trước khi xuất.", [String(item.id)]));
    return found;
  });
  const activity: EngagementWorkTime[] = [];
  for (const item of items) activity.push(...await readActivity(item.id, days, signal));
  return {
    partnerName,
    generatedAt: new Date(),
    days,
    items,
    people: partnerPerformanceRows(items, members),
    activity: activityPeople(activity),
    groups: partnerGroups(items),
  };
}
