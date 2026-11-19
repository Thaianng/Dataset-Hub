import { language, intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { jsPDF as JsPDF } from "jspdf";
import { autoTable, type RowInput } from "jspdf-autotable";
import regularUrl from "assets/fonts/BeVietnamPro-Regular.ttf";
import boldUrl from "assets/fonts/BeVietnamPro-Bold.ttf";
import { partnerImageTotals, type PartnerPerformanceReport } from "./partner-performance-data";
import {
  acceptanceRate, bucketLabels, groupPerformance, sumValues,
  type GroupedPerson, type PerformanceBucket, type PerformanceRole, type PerformanceValues,
} from "./performance-groups";

export type ReportFonts = { regular: string; bold: string };
const palette = {
  ink: "#252622", muted: "#64675f", red: "#b00024", rule: "#d9dcd5", wash: "#f4f5f1",
};
const margin = 42;
const zone = "Asia/Ho_Chi_Minh";
const number = (value: number | null | undefined): string => (value == null ? "—" : value.toLocaleString(intlLocale));
const plain = (value: string): string => value.normalize("NFC").replace(/[\p{Cc}\p{Cf}]/gu, " ");
const date = (value: Date): string => value.toLocaleString(intlLocale, {
  timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
});
const minutes = (value: number): string => (value > 0 && value < 6000 ? "<0,1" :
  (value / 60000).toLocaleString(intlLocale, { maximumFractionDigits: 1 }));
const rate = (values: { accepted_images: number; rejected_images: number } | null): string => {
  const share = values && acceptanceRate(values.accepted_images, values.rejected_images);
  return share == null ? "—" : `${(share * 100).toLocaleString(intlLocale, { maximumFractionDigits: 1 })}%`;
};
const imageKeys = ["assigned_images", "accepted_images", "rejected_images", "returned_images", "unlabeled_images"] as const;
const timeKeys = ["annotation", "validation", "acceptance", "unclassified", "total"] as const;
const roleLabels = {
  administrator: "Quản trị đối tác", reviewer: "Reviewer", annotator: "Annotator", former: bucketLabels.former,
} as const;
const groupCell = { fontStyle: "bold", fillColor: palette.wash } as const;
const personCell = {
  cellPadding: {
    top: 7, bottom: 7, left: 16, right: 6,
  },
} as const;
const totalCell = { fontStyle: "bold" } as const;

async function readFont(url: string): Promise<string> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(formatMessage("Không tải được phông chữ PDF: HTTP {0} · {1}", [String(response.status), String(url)]));
  const bytes = new Uint8Array(await response.arrayBuffer());
  let binary = "";
  for (let start = 0; start < bytes.length; start += 8192) {
    binary += String.fromCharCode(...bytes.subarray(start, start + 8192));
  }
  return btoa(binary);
}

export async function loadReportFonts(): Promise<ReportFonts> {
  const [regular, bold] = await Promise.all([readFont(regularUrl), readFont(boldUrl)]);
  return { regular, bold };
}

export function createPartnerPerformancePdf(report: PartnerPerformanceReport, fonts: ReportFonts): Blob {
  const doc = new JsPDF({
    unit: "pt", format: "a4", compress: true, putOnlyUsedFonts: true,
  });
  doc.addFileToVFS("Report-Regular.ttf", fonts.regular);
  doc.addFileToVFS("Report-Bold.ttf", fonts.bold);
  doc.addFont("Report-Regular.ttf", "Report", "normal");
  doc.addFont("Report-Bold.ttf", "Report", "bold");
  doc.setProperties({
    title: formatMessage("Hiệu suất gán nhãn · {0}", [String(plain(report.partnerName))]),
    author: "Dataset Hub",
    subject: translate("Kết quả review ảnh và thời gian hoạt động ước tính"),
    creator: "Dataset Hub",
  });
  doc.setLanguage(language);
  const width = doc.internal.pageSize.getWidth();
  const height = doc.internal.pageSize.getHeight();
  const contentWidth = width - margin * 2;

  function text(value: string, x: number, y: number, size: number, weight: "normal" | "bold", color: string): void {
    doc.setFont("Report", weight); doc.setFontSize(size); doc.setTextColor(color);
    doc.text(plain(value), x, y);
  }
  function paragraph(value: string, y: number): number {
    doc.setFont("Report", "normal"); doc.setFontSize(9); doc.setTextColor(palette.muted);
    const lines: string[] = doc.splitTextToSize(plain(value), contentWidth);
    doc.text(lines, margin, y, { lineHeightFactor: 1.45 });
    return y + lines.length * 13 + 10;
  }
  function heading(value: string, y: number): number {
    text(value, margin, y, 19, "bold", palette.ink);
    return y + 24;
  }
  function section(value: string, y: number): number {
    if (y + 160 > height - 55) { doc.addPage(); return heading(value, 96); }
    return heading(value, y + 18);
  }
  function table(headers: string[], body: RowInput[], y: number, nameWidth: number, striped = true): number {
    let bottom = y;
    autoTable(doc, {
      startY: y,
      margin: {
        top: 80, bottom: 55, left: margin, right: margin,
      },
      head: [headers],
      body,
      theme: "plain",
      rowPageBreak: "avoid",
      showHead: "everyPage",
      styles: {
        font: "Report",
        fontStyle: "normal",
        fontSize: 9,
        textColor: palette.ink,
        cellPadding: {
          top: 8, bottom: 8, left: 6, right: 6,
        },
        lineWidth: 0,
        overflow: "linebreak",
        valign: "top",
      },
      headStyles: {
        fillColor: palette.wash, fontStyle: "bold", textColor: palette.ink, fontSize: 8,
      },
      alternateRowStyles: striped ? { fillColor: "#fafbf8" } : {},
      columnStyles: Object.fromEntries(headers.map((_, index) => [index, index === 0 ?
        { cellWidth: nameWidth, halign: "left" } : { halign: "right" }])),
      didDrawCell: ({ cell, section: tableSection, row }) => {
        if (tableSection !== "body" || row.index === body.length - 1) return;
        doc.setDrawColor(palette.rule); doc.setLineWidth(0.3);
        doc.line(cell.x, cell.y + cell.height, cell.x + cell.width, cell.y + cell.height);
      },
      didDrawPage: ({ cursor }) => {
        if (!cursor) throw new Error(translate("Không xác định được vị trí kết thúc bảng PDF."));
        bottom = cursor.y;
      },
    });
    return bottom + 24;
  }
  function note(value: string, y: number): number {
    const estimate = doc.splitTextToSize(plain(value), contentWidth).length * 13 + 10;
    if (y + estimate > height - 55) { doc.addPage(); return paragraph(value, 88); }
    return paragraph(value, y);
  }

  let y = heading(translate("Hiệu suất gán nhãn"), 96);
  doc.setFont("Report", "normal"); doc.setFontSize(14); doc.setTextColor(palette.ink);
  const partnerLines: string[] = doc.splitTextToSize(plain(report.partnerName), contentWidth);
  doc.text(partnerLines, margin, y, { lineHeightFactor: 1.4 });
  y += partnerLines.length * 20 + 14;
  y = paragraph(formatMessage("Xuất lúc {0} (GMT+7) · {1} đợt giao dataset", [String(date(report.generatedAt)), String(report.items.length)]), y);
  const totals = partnerImageTotals(report.items);
  const metrics = [
    [translate("Ảnh bàn giao"), totals?.delivered], [translate("Được reviewer duyệt"), totals?.accepted],
    ["Cần sửa", totals?.rejected], [translate("Duyệt không nhãn"), totals?.unlabeled],
  ] as const;
  metrics.forEach(([label, value], index) => {
    const x = margin + (contentWidth / metrics.length) * index;
    text(number(value), x, y + 24, 26, "bold", index === 2 && value ? palette.red : palette.ink);
    text(label, x, y + 46, 8, "normal", palette.muted);
  });
  y += 78;
  const membership = new Map(report.groups.flatMap((group) => group.annotator_ids
    .map((id) => [id, group.id] as const)));
  const roles = new Map(report.people.map((person) => [person.id, (person.administrator ? "administrator" :
    person.reviewer ? "reviewer" : "annotator") as PerformanceRole]));
  const person = <K extends string>(
    id: number, name: string, values: PerformanceValues<K> | null,
  ): GroupedPerson<K> => ({
    id, name, role: roles.get(id) ?? "former", groupId: membership.get(id) ?? null, values,
  });
  const imageBuckets = groupPerformance(imageKeys, report.groups, [...report.people]
    .sort((first, second) => first.name.localeCompare(second.name, "vi", { numeric: true }))
    .map((row) => person(row.id, row.name, row.statistics)));
  const timeBuckets = groupPerformance(timeKeys, report.groups, report.activity
    .map((row) => person(row.id, row.name, { ...row.stages, total: row.total })));
  const bucketLabel = <K extends string>(bucket: PerformanceBucket<K>): string => (bucket.kind === "group" ?
    plain(bucket.name ?? "") : translate(bucketLabels[bucket.kind]));
  function groupedRows<K extends string>(
    keys: readonly K[], buckets: PerformanceBucket<K>[], cells: (values: PerformanceValues<K> | null) => string[],
    label: (row: GroupedPerson<K>) => string,
  ): RowInput[] {
    if (!buckets.length) return [];
    const rows: RowInput[] = buckets.flatMap((bucket) => [
      [formatMessage("{0} · {1} người", [bucketLabel(bucket), String(bucket.people.length)]), ...cells(bucket.totals)]
        .map((content) => ({ content, styles: groupCell })),
      ...bucket.people.map((row) => [{ content: label(row), styles: personCell }, ...cells(row.values)]),
    ]);
    const total = sumValues(keys, buckets.map((bucket) => bucket.totals));
    rows.push([translate("Tổng cộng"), ...cells(total)].map((content) => ({ content, styles: totalCell })));
    return rows;
  }

  text(translate("Tổng hợp theo nhóm"), margin, y, 11, "bold", palette.ink);
  y = paragraph(translate("Nhóm theo danh sách thành viên hiện tại. Số ảnh là kết quả tại thời điểm xuất; phút hoạt động tính trong kỳ đã chọn."), y + 20);
  const everyone = new Map<number, GroupedPerson<never>>();
  for (const bucket of [...imageBuckets, ...timeBuckets]) {
    for (const row of bucket.people) everyone.set(row.id, { ...row, values: {} });
  }
  const imageTotals = new Map(imageBuckets.map((bucket) => [bucket.key, bucket.totals]));
  const timeTotals = new Map(timeBuckets.map((bucket) => [bucket.key, bucket.totals?.total ?? 0]));
  const noImages = {
    assigned_images: 0, accepted_images: 0, rejected_images: 0, returned_images: 0, unlabeled_images: 0,
  };
  const summary = groupPerformance([] as never[], report.groups, [...everyone.values()]);
  const summaryRows: RowInput[] = summary.map((bucket) => {
    const images = imageTotals.has(bucket.key) ? imageTotals.get(bucket.key)! : noImages;
    return [bucketLabel(bucket), number(bucket.people.length), number(images?.assigned_images),
      number(images?.accepted_images), number(images?.rejected_images), rate(images),
      minutes(timeTotals.get(bucket.key) ?? 0)];
  });
  if (summaryRows.length) {
    const images = sumValues(imageKeys, imageBuckets.map((bucket) => bucket.totals));
    summaryRows.push([translate("Tổng cộng"), number(everyone.size), number(images?.assigned_images),
      number(images?.accepted_images), number(images?.rejected_images), rate(images),
      minutes(timeBuckets.reduce((sum, bucket) => sum + (bucket.totals?.total ?? 0), 0))]
      .map((content) => ({ content, styles: totalCell })));
  }
  y = table([translate("Nhóm"), translate("Người"), translate("Ảnh giao"), translate("Được duyệt"), "Cần sửa",
    translate("Tỷ lệ đạt"), translate("Phút hoạt động")],
  summaryRows.length ? summaryRows : [[{ content: translate("Chưa có thành viên"), colSpan: 7 }]],
  y,
  150);

  y = section(translate("Kết quả theo người thực hiện"), y);
  y = paragraph(translate("Kết quả review tại thời điểm xuất, tổng hợp theo đợt giao."), y);
  const performance = groupedRows(imageKeys, imageBuckets, (values) => [...imageKeys.map((key) => number(values?.[key])), rate(values)], (row) => `${plain(row.name)}\n${translate(roleLabels[row.role])}`);
  y = table(["Người thực hiện", translate("Ảnh giao"), translate("Được duyệt"), "Cần sửa", translate("Từng trả sửa"), "Không nhãn",
    translate("Tỷ lệ đạt")],
  performance.length ? performance : [[{ content: translate("Chưa có thành viên"), colSpan: 7 }]],
  y,
  150,
  false);
  y = note(translate("Từng trả sửa gồm cả ảnh đã sửa và duyệt lại. Không nhãn là ảnh được reviewer duyệt sau khi xóa toàn bộ nhãn, nằm trong số ảnh được duyệt."), y);
  y = section("Thời gian hoạt động", y);
  const started = new Date(report.generatedAt.getTime() - report.days * 86400000);
  y = paragraph(`${date(started)} – ${date(report.generatedAt)} (GMT+7)`, y);
  y = paragraph(translate("Đơn vị: phút hoạt động. Log cũ chưa ghi giai đoạn được giữ ở cột Chưa phân loại."), y);
  const timeRows = groupedRows(timeKeys, timeBuckets, (values) => timeKeys.map((key) => (values ? minutes(values[key]) : "—")), (row) => plain(row.name));
  y = table(["Người thực hiện", translate("Gán nhãn"), "Review", "Nghiệm thu", translate("Chưa phân loại"), translate("Tổng phút")],
    timeRows.length ? timeRows : [[{ content: translate("Chưa có log hoạt động trong kỳ"), colSpan: 6 }]],
    y,
    169,
    false);
  y = note(translate("Ước tính từ thao tác khi job có focus; loại khoảng gián đoạn từ 100 giây. Log gửi khoảng 90 giây/lần. Thời gian tính trong kỳ, số ảnh là trạng thái tại thời điểm xuất."), y);
  y = section(translate("Phạm vi bàn giao"), y);
  y = paragraph(translate("Mỗi dòng là một đợt giao. Đợt đã đóng giữ thống kê tại thời điểm đóng."), y);
  const datasetRows: RowInput[] = report.items.map((item) => [
    formatMessage("{0} Đợt #{1} · {2}", [String(plain(item.dataset_name)), String(item.id), String(item.closed ? "Đã đóng" : "Đang thực hiện")]),
    number(item.image_stats?.delivered), number(item.image_stats?.assigned), number(item.image_stats?.accepted),
    number(item.image_stats?.rejected), number(item.image_stats?.unlabeled),
  ]);
  y = table([translate("Dataset / Đợt giao"), translate("Bàn giao"), translate("Đã chia job"), translate("Được duyệt"), "Cần sửa", "Không nhãn"],
    datasetRows.length ? datasetRows : [[{ content: translate("Chưa có đợt giao dataset"), colSpan: 6 }]],
    y,
    192);
  y = note(translate("Tổng ảnh tính theo lượt bàn giao; một ảnh có thể xuất hiện ở nhiều đợt. Dấu — biểu thị dữ liệu cũ chưa có thống kê."), y);
  if (totals?.unattributed) note(`${number(totals.unattributed)} ảnh cũ chưa xác định được annotator tại thời điểm duyệt.`, y);

  const pages = doc.getNumberOfPages();
  for (let page = 1; page <= pages; page++) {
    doc.setPage(page);
    text("Dataset Hub", margin, 34, 10, "bold", palette.red);
    doc.setFont("Report", "normal"); doc.setFontSize(8); doc.setTextColor(palette.muted);
    doc.text(translate("BÁO CÁO ĐỐI TÁC"), width - margin, 34, { align: "right" });
    doc.setDrawColor(palette.rule); doc.setLineWidth(0.5); doc.line(margin, 49, width - margin, 49);
    doc.line(margin, height - 38, width - margin, height - 38);
    text(translate("Hiệu suất gán nhãn · GMT+7"), margin, height - 23, 8, "normal", palette.muted);
    doc.text(`${page} / ${pages}`, width - margin, height - 23, { align: "right" });
  }
  return doc.output("blob");
}
