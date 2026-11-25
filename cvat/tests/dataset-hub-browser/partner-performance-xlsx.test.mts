// node --experimental-strip-types --import ./tests/dataset-hub-browser/i18n-loader.mjs --test tests/dataset-hub-browser/partner-performance-xlsx.test.mts
import assert from "node:assert/strict";
import { test } from "node:test";
import ExcelJS from "exceljs";
import { createPartnerPerformanceWorkbook } from "../../cvat-ui/src/components/dataset-hub/pages/partner-performance-xlsx.ts";
import type { PartnerPerformanceReport } from "../../cvat-ui/src/components/dataset-hub/pages/partner-performance-data.ts";

const stats = (assigned: number, accepted: number, rejected: number) => ({
  assigned_images: assigned, accepted_images: accepted, rejected_images: rejected, returned_images: 1, unlabeled_images: 0,
});
const engagement = (id: number, closed: boolean, delivered: number | null) => ({
  id, dataset_name: `Dataset ${id}`, closed,
  image_stats: delivered === null ? null : { delivered, assigned: delivered, accepted: 3, rejected: 1, unlabeled: 0, unattributed: 0 },
});
const report = {
  partnerName: "Đối tác A", generatedAt: new Date("2026-11-25T03:00:00Z"), days: 7,
  items: [engagement(5, false, 40), engagement(6, true, null)],
  groups: [{ id: 1, name: "Nhóm 1", reviewer_ids: [], annotator_ids: [10, 11], active_jobs: 0 }],
  people: [
    { id: 10, name: "An", reviewer: false, administrator: false, statistics: stats(20, 8, 2) },
    { id: 11, name: "Bình", reviewer: false, administrator: false, statistics: stats(10, 0, 0) },
    { id: 12, name: "Chi", reviewer: true, administrator: false, statistics: null },
  ],
  activity: [{ id: 10, name: "An", stages: { annotation: 90_000, validation: 0, acceptance: 0, unclassified: 30_000 },
    total: 120_000, lastSeen: "" }],
} as unknown as PartnerPerformanceReport;

async function read(): Promise<ExcelJS.Workbook> {
  const blob = await createPartnerPerformanceWorkbook(report);
  assert.equal(blob.type, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
  const book = new ExcelJS.Workbook();
  await book.xlsx.load(await blob.arrayBuffer());
  return book;
}
// Blank cells read back as undefined, padded to the sheet width.
const rowsOf = (sheet: ExcelJS.Worksheet): unknown[][] => Array.from({ length: sheet.rowCount }, (_, index) => {
  const row = sheet.getRow(index + 1);
  return Array.from({ length: sheet.columnCount }, (__, column) => row.getCell(column + 1).value ?? undefined);
});

test("the workbook has one sheet per report section", async () => {
  const book = await read();
  assert.deepEqual(book.worksheets.map((sheet) => sheet.name),
    ["Tổng hợp theo nhóm", "Kết quả theo người thực hiện", "Thời gian hoạt động", "Phạm vi bàn giao"]);
});

test("people rows keep counts as numbers, under their group subtotal, with a grand total", async () => {
  const sheet = (await read()).getWorksheet("Kết quả theo người thực hiện")!;
  const rows = rowsOf(sheet);
  assert.deepEqual(rows[0].slice(0, 4), ["Nhóm", "Người thực hiện", "Vai trò", "Ảnh giao"]);
  assert.deepEqual(rows[1].slice(0, 5), ["Nhóm 1", "Nhóm 1 · 2 người", undefined, 30, 8]);
  assert.deepEqual(rows[2].slice(0, 8), ["Nhóm 1", "An", "Người gán nhãn", 20, 8, 2, 1, 0]);
  assert.equal(rows[2][8], 0.8);
  assert.equal(sheet.getCell("I3").numFmt, "0.0%");
  // Nobody reviewed yet: no rate rather than 0%.
  assert.equal(rows[3][8], undefined);
  // A member without statistics leaves blank cells, and the totals cannot be known either.
  assert.deepEqual(rows[5].slice(0, 4), ["Reviewer & quản trị", "Chi", "Người duyệt", undefined]);
  assert.equal(rows[6][0], "Tổng cộng");
  assert.equal(rows[6][3], undefined);
  assert.equal(sheet.getRow(2).font?.bold, true);
  assert.equal(sheet.autoFilter, "A1:I1");
});

test("activity is in minutes and the scope lists every engagement", async () => {
  const book = await read();
  const time = rowsOf(book.getWorksheet("Thời gian hoạt động")!);
  assert.deepEqual(time[2], ["Nhóm 1", "An", 1.5, 0, 0, 0.5, 2]);
  assert.equal(time[3][0], "Tổng cộng");
  const scope = rowsOf(book.getWorksheet("Phạm vi bàn giao")!);
  assert.deepEqual(scope[1], ["Dataset 5", 5, "Đang thực hiện", 40, 40, 3, 1, 0]);
  assert.deepEqual(scope[2].slice(0, 4), ["Dataset 6", 6, "Đã đóng", undefined]);
  const summary = book.getWorksheet("Tổng hợp theo nhóm")!;
  assert.equal(summary.getCell("A2").value, "Đối tác A");
  assert.equal(summary.getCell("A7").value, null);
  assert.deepEqual(rowsOf(summary)[9].slice(0, 6), ["Nhóm 1", 2, 30, 8, 2, 0.8]);
});
