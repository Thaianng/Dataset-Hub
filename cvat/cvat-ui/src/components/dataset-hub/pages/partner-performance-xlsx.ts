import { formatMessage, translate } from "i18n";
import { intlLocale } from "i18n/language";
import ExcelJS from "exceljs";
import type { DatasetEngagement } from "../api/client";
import {
  partnerImageTotals, partnerPerformanceRows, type PartnerPerformanceReport, type PerformanceRow,
} from "./partner-performance-data";
import {
  acceptanceRate, bucketLabels, groupPerformance, sumValues,
  type GroupedPerson, type PerformanceBucket, type PerformanceRole, type PerformanceValues,
} from "./performance-groups";

// Numbers stay numbers so the sheet can be summed, filtered and sorted; formats only change how they read.
type Cell = string | number | null;
const zone = "Asia/Ho_Chi_Minh";
const minuteFormat = "#,##0.0";
const countFormat = "#,##0";
const rateFormat = "0.0%";
const wash = "FFF4F5F1";
const plain = (value: string): string => value.normalize("NFC").replace(/[\p{Cc}\p{Cf}]/gu, " ");
const date = (value: Date): string => value.toLocaleString(intlLocale, {
  timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
});
const minutes = (value: number | null | undefined): number | null => (value == null ? null : value / 60000);
const rate = (values: { accepted_images: number; rejected_images: number } | null): number | null => (
  values && acceptanceRate(values.accepted_images, values.rejected_images));
const imageKeys = [
  "assigned_images", "accepted_images", "rejected_images", "waiting_images", "in_progress_images", "untouched_images",
  "returned_images", "unlabeled_images",
] as const;
type ImageCounts = PerformanceValues<typeof imageKeys[number]>;
/** Every image someone has worked on: decided by a reviewer, sent for review, or still in an unsent job. */
const labeled = (values: ImageCounts | null): number | null => (values && values.accepted_images +
  values.rejected_images + values.waiting_images + values.in_progress_images);
const timeKeys = ["annotation", "validation", "acceptance", "unclassified", "total"] as const;
const roleLabels = {
  administrator: "Quản trị đối tác", reviewer: "Reviewer", annotator: "Annotator", former: bucketLabels.former,
} as const;

/** Excel refuses sheet names over 31 characters or with []:*?/\ in them. */
const sheetName = (value: string): string => value.replace(/[[\]:*?/\\]/g, " ").slice(0, 31);

type Column = { header: string; width: number; format?: string };

function addTable(
  sheet: ExcelJS.Worksheet, top: number, columns: Column[], rows: Cell[][],
  options: { totalRow?: Cell[]; groupRows?: Set<number> } = {},
): number {
  columns.forEach((column, index) => {
    const current = sheet.getColumn(index + 1);
    current.width = Math.max(current.width ?? 0, column.width);
  });
  const head = sheet.getRow(top);
  head.values = columns.map((column) => column.header);
  head.font = { bold: true };
  head.alignment = { vertical: "middle", wrapText: true };
  // Per cell: a row-wide fill would shade the whole sheet row, past the table.
  columns.forEach((_, index) => { head.getCell(index + 1).fill = { type: "pattern", pattern: "solid", fgColor: { argb: wash } }; });
  const body = options.totalRow ? [...rows, options.totalRow] : rows;
  body.forEach((values, offset) => {
    const row = sheet.getRow(top + 1 + offset);
    row.values = values;
    columns.forEach((column, index) => { if (column.format) row.getCell(index + 1).numFmt = column.format; });
    if (options.groupRows?.has(offset) || (options.totalRow && offset === rows.length)) row.font = { bold: true };
  });
  return top + body.length + 1;
}

function notes(sheet: ExcelJS.Worksheet, top: number, lines: string[]): number {
  lines.forEach((line, offset) => {
    const cell = sheet.getCell(top + offset, 1);
    cell.value = plain(line);
    cell.font = { italic: true, color: { argb: "FF64675F" } };
  });
  return top + lines.length;
}

export async function createPartnerPerformanceWorkbook(report: PartnerPerformanceReport): Promise<Blob> {
  const book = new ExcelJS.Workbook();
  book.creator = "Dataset Hub";
  book.created = report.generatedAt;
  book.title = formatMessage("Hiệu suất gán nhãn · {0}", [plain(report.partnerName)]);

  const membership = new Map(report.groups
    .flatMap((group) => group.annotator_ids.map((id) => [id, group.id] as const)));
  const roles = new Map([...report.members, ...report.people].map((person) => [person.id, (person.administrator ? "administrator" :
    person.reviewer ? "reviewer" : "annotator") as PerformanceRole]));
  const person = <K extends string>(
    id: number, name: string, values: PerformanceValues<K> | null,
  ): GroupedPerson<K> => ({
    id, name, role: roles.get(id) ?? "former", groupId: membership.get(id) ?? null, values,
  });
  const imagesByGroup = (rows: PerformanceRow[]): PerformanceBucket<typeof imageKeys[number]>[] => groupPerformance(
    imageKeys, report.groups, [...rows]
      .sort((first, second) => first.name.localeCompare(second.name, "vi", { numeric: true }))
      .map((row) => person(row.id, row.name, row.statistics)),
  );
  const imageBuckets = imagesByGroup(report.people);
  const timeBuckets = groupPerformance(timeKeys, report.groups, report.activity
    .map((row) => person(row.id, row.name, { ...row.stages, total: row.total })));
  const bucketLabel = <K extends string>(bucket: PerformanceBucket<K>): string => (bucket.kind === "group" ?
    plain(bucket.name ?? "") : translate(bucketLabels[bucket.kind]));
  /** A bold subtotal row per group, then its people; the group column repeats so a filter keeps them together. */
  function groupedRows<K extends string>(
    buckets: PerformanceBucket<K>[], cells: (values: PerformanceValues<K> | null) => Cell[],
    label: (row: GroupedPerson<K>) => Cell[], labelColumns: number,
  ): { rows: Cell[][]; groupRows: Set<number> } {
    const rows: Cell[][] = [];
    const groupRows = new Set<number>();
    for (const bucket of buckets) {
      const name = bucketLabel(bucket);
      groupRows.add(rows.length);
      rows.push([name, formatMessage("{0} · {1} người", [name, String(bucket.people.length)]), ...Array<Cell>(labelColumns).fill(null), ...cells(bucket.totals)]);
      for (const row of bucket.people) rows.push([name, plain(row.name), ...label(row), ...cells(row.values)]);
    }
    return { rows, groupRows };
  }

  // Summary: headline numbers and one row per group.
  const summary = book.addWorksheet(sheetName(translate("Tổng hợp theo nhóm")), { views: [{ showGridLines: false }] });
  summary.getCell("A1").value = translate("Hiệu suất gán nhãn");
  summary.getCell("A1").font = { bold: true, size: 16 };
  summary.getCell("A2").value = plain(report.partnerName);
  summary.getCell("A2").font = { size: 13 };
  const started = new Date(report.generatedAt.getTime() - report.days * 86400000);
  summary.getCell("A3").value = formatMessage("Xuất lúc {0} (GMT+7) · {1} đợt giao dataset", [date(report.generatedAt), String(report.items.length)]);
  summary.getCell("A4").value = `${translate("Kỳ hoạt động")}: ${date(started)} – ${date(report.generatedAt)} (GMT+7)`;
  const totals = partnerImageTotals(report.items);
  const metrics: [string, number | undefined][] = [
    [translate("Ảnh bàn giao"), totals?.delivered], [translate("Đối tác đã duyệt"), totals?.accepted],
    [translate("Cần sửa"), totals?.rejected], [translate("Duyệt không nhãn"), totals?.unlabeled],
  ];
  metrics.forEach(([label, value], index) => {
    const name = summary.getCell(6, index + 1);
    name.value = label; name.font = { color: { argb: "FF64675F" } };
    const cell = summary.getCell(7, index + 1);
    cell.value = value ?? null; cell.numFmt = countFormat; cell.font = { bold: true, size: 14 };
  });
  const everyone = new Map<number, GroupedPerson<never>>();
  for (const bucket of [...imageBuckets, ...timeBuckets]) {
    for (const row of bucket.people) everyone.set(row.id, { ...row, values: {} });
  }
  const imageTotals = new Map(imageBuckets.map((bucket) => [bucket.key, bucket.totals]));
  const timeTotals = new Map(timeBuckets.map((bucket) => [bucket.key, bucket.totals?.total ?? 0]));
  const noImages = sumValues(imageKeys, []);
  const headline = (images: ImageCounts | null): Cell[] => [
    images?.assigned_images ?? null, labeled(images), images?.accepted_images ?? null, images?.rejected_images ?? null,
    images?.waiting_images ?? null, rate(images),
  ];
  const summaryRows: Cell[][] = groupPerformance([] as never[], report.groups, [...everyone.values()]).map((bucket) => {
    const images = imageTotals.has(bucket.key) ? imageTotals.get(bucket.key)! : noImages;
    return [bucketLabel(bucket), bucket.people.length, ...headline(images), minutes(timeTotals.get(bucket.key) ?? 0)];
  });
  const allImages = sumValues(imageKeys, imageBuckets.map((bucket) => bucket.totals));
  let next = addTable(summary, 9, [
    { header: translate("Nhóm"), width: 30 }, { header: translate("Người"), width: 18, format: countFormat },
    { header: translate("Ảnh giao"), width: 18, format: countFormat }, { header: translate("Ảnh đã gán"), width: 18, format: countFormat },
    { header: translate("Đối tác đã duyệt"), width: 12, format: countFormat }, { header: translate("Cần sửa"), width: 12, format: countFormat },
    { header: translate("Chờ đối tác duyệt"), width: 12, format: countFormat }, { header: translate("Tỷ lệ đạt"), width: 12, format: rateFormat },
    { header: translate("Phút hoạt động"), width: 16, format: minuteFormat },
  ], summaryRows, summaryRows.length ? {
    totalRow: [translate("Tổng cộng"), everyone.size, ...headline(allImages),
      minutes(timeBuckets.reduce((sum, bucket) => sum + (bucket.totals?.total ?? 0), 0))],
  } : {});
  notes(summary, next + 1, [translate("Nhóm theo danh sách thành viên hiện tại. Số ảnh là kết quả tại thời điểm xuất; phút hoạt động tính trong kỳ đã chọn.")]);

  // Review results per person: all chosen engagements together, then one sheet each when there are several.
  const count = { width: 14, format: countFormat };
  const imageCells = (values: ImageCounts | null): Cell[] => [
    values?.assigned_images ?? null,
    labeled(values),
    ...imageKeys.slice(1).map((key) => values?.[key] ?? null),
    rate(values),
  ];
  function addPeopleSheet(
    name: string, buckets: PerformanceBucket<typeof imageKeys[number]>[], items: DatasetEngagement[],
  ): ExcelJS.Worksheet {
    const sheet = book.addWorksheet(name, { views: [{ state: "frozen", ySplit: 1 }] });
    const table = groupedRows(buckets, imageCells, (row) => [translate(roleLabels[row.role])], 1);
    const end = addTable(sheet, 1, [
      { header: translate("Nhóm"), width: 26 }, { header: translate("Người thực hiện"), width: 30 },
      { header: translate("Vai trò"), width: 20 }, { header: translate("Ảnh giao"), ...count },
      { header: translate("Ảnh đã gán"), ...count }, { header: translate("Đối tác đã duyệt"), ...count },
      { header: translate("Cần sửa"), ...count }, { header: translate("Chờ đối tác duyệt"), ...count },
      { header: translate("Đang gán, chưa gửi"), ...count }, { header: translate("Chưa gán"), ...count },
      { header: translate("Từng trả sửa"), ...count }, { header: translate("Không nhãn"), ...count },
      { header: translate("Tỷ lệ đạt"), width: 12, format: rateFormat },
    ], table.rows, {
      groupRows: table.groupRows,
      totalRow: table.rows.length ? [translate("Tổng cộng"), null, null,
        ...imageCells(sumValues(imageKeys, buckets.map((bucket) => bucket.totals)))] : undefined,
    });
    const unassigned = items.flatMap((item) => item.jobs).filter((job) => job.assignee_id === null)
      .reduce((sum, job) => sum + job.images, 0);
    notes(sheet, end + 1, [
      translate("Ảnh đã gán = Đối tác đã duyệt + Cần sửa + Chờ đối tác duyệt + Đang gán, chưa gửi. Đối tác đã duyệt chưa phải là đã nghiệm thu."),
      translate("Ảnh đã có kết quả duyệt tính cho người gán lúc duyệt; ảnh còn lại và Ảnh giao tính cho người đang giữ job, nên hai số có thể lệch khi job đổi người."),
      ...(unassigned ? [formatMessage("{0} ảnh nằm trong job chưa giao cho ai, không tính ở bảng này.", [unassigned.toLocaleString(intlLocale)])] : []),
      translate("Từng trả sửa gồm cả ảnh đã sửa và duyệt lại. Không nhãn là ảnh đối tác duyệt sau khi xóa toàn bộ nhãn, nằm trong số ảnh đối tác đã duyệt."),
    ]);
    return sheet;
  }
  const everyoneSheet = sheetName(translate("Kết quả theo người thực hiện"));
  const peopleSheets = [addPeopleSheet(everyoneSheet, imageBuckets, report.items)];
  if (report.items.length > 1) {
    for (const item of report.items) {
      const involved = partnerPerformanceRows([item], []).filter((row) => (
        row.statistics === null || imageKeys.some((key) => row.statistics![key] > 0)));
      // The id keeps names unique after Excel's 31-character cut.
      const name = sheetName(`${item.id} ${plain(item.dataset_name)}`);
      peopleSheets.push(addPeopleSheet(name, imagesByGroup(involved), [item]));
    }
  }

  // Activity minutes in the chosen period.
  const time = book.addWorksheet(sheetName(translate("Thời gian hoạt động")), { views: [{ state: "frozen", ySplit: 1 }] });
  const activity = groupedRows(timeBuckets, (values) => timeKeys.map((key) => minutes(values?.[key])), () => [], 0);
  const spent = sumValues(timeKeys, timeBuckets.map((bucket) => bucket.totals));
  const minute = { width: 14, format: minuteFormat };
  next = addTable(time, 1, [
    { header: translate("Nhóm"), width: 26 }, { header: translate("Người thực hiện"), width: 30 },
    { header: translate("Gán nhãn"), ...minute }, { header: translate("Review"), ...minute }, { header: translate("Nghiệm thu"), ...minute },
    { header: translate("Chưa phân loại"), ...minute }, { header: translate("Tổng phút"), ...minute },
  ], activity.rows, {
    groupRows: activity.groupRows,
    totalRow: activity.rows.length ? [translate("Tổng cộng"), null, ...timeKeys.map((key) => minutes(spent?.[key]))] : undefined,
  });
  notes(time, next + 1, [
    `${date(started)} – ${date(report.generatedAt)} (GMT+7)`,
    translate("Đơn vị: phút hoạt động. Log cũ chưa ghi giai đoạn được giữ ở cột Chưa phân loại."),
    translate("Ước tính từ thao tác khi job có focus; loại khoảng gián đoạn từ 100 giây. Log gửi khoảng 90 giây/lần. Thời gian tính trong kỳ, số ảnh là trạng thái tại thời điểm xuất."),
  ]);

  // Delivery scope: one row per engagement.
  const scope = book.addWorksheet(sheetName(translate("Phạm vi bàn giao")), { views: [{ state: "frozen", ySplit: 1 }] });
  next = addTable(scope, 1, [
    { header: translate("Dataset"), width: 36 }, { header: translate("Đợt giao"), width: 10 }, { header: translate("Trạng thái"), width: 16 },
    { header: translate("Bàn giao"), ...count }, { header: translate("Đã chia job"), ...count }, { header: translate("Đối tác đã duyệt"), ...count },
    { header: translate("Cần sửa"), ...count }, { header: translate("Không nhãn"), ...count },
  ], report.items.map((item) => [plain(item.dataset_name), item.id, translate(item.closed ? "Đã đóng" : "Đang thực hiện"),
    item.image_stats?.delivered ?? null, item.image_stats?.assigned ?? null, item.image_stats?.accepted ?? null,
    item.image_stats?.rejected ?? null, item.image_stats?.unlabeled ?? null]));
  const scopeNotes = [
    translate("Mỗi dòng là một đợt giao. Đợt đã đóng giữ thống kê tại thời điểm đóng."),
    translate("Tổng ảnh tính theo lượt bàn giao; một ảnh có thể xuất hiện ở nhiều đợt. Ô trống là dữ liệu cũ chưa có thống kê."),
  ];
  if (totals?.unattributed) scopeNotes.push(`${totals.unattributed.toLocaleString(intlLocale)} ảnh cũ chưa xác định được annotator tại thời điểm duyệt.`);
  notes(scope, next + 1, scopeNotes);

  for (const sheet of [...peopleSheets, time, scope]) {
    if (sheet.rowCount > 1) {
      sheet.autoFilter = { from: { row: 1, column: 1 }, to: { row: 1, column: sheet.columnCount } };
    }
  }
  const buffer = await book.xlsx.writeBuffer();
  return new Blob([buffer], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
}
