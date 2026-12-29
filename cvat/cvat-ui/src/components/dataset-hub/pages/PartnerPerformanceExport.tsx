import { translate } from "i18n";
import { useEffect, useRef, useState } from "react";
import {
  Alert, Button, Select, Space,
} from "antd";
import { FileExcelOutlined } from "@ant-design/icons";
import type { DatasetEngagement, PartnerMember } from "../api/client";
import { collectPartnerPerformance } from "./partner-performance-data";

export default function PartnerPerformanceExport({
  partnerName, items, members,
}: { partnerName: string; items: DatasetEngagement[]; members: PartnerMember[] }): JSX.Element {
  const [days, setDays] = useState(7);
  const [chosen, setChosen] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  // Nothing chosen means every engagement; one closed or reassigned meanwhile simply drops out.
  const selected = items.filter((item) => chosen.includes(item.id));
  const scope = selected.length ? selected : items;
  async function download(): Promise<void> {
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true); setError(null);
    try {
      const [report, workbook] = await Promise.all([
        collectPartnerPerformance(partnerName, scope, members, days, controller.signal),
        import("./partner-performance-xlsx"),
      ]);
      const blob = await workbook.createPartnerPerformanceWorkbook(report);
      if (controller.signal.aborted) return;
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      const stamp = report.generatedAt.toLocaleDateString("sv-SE", { timeZone: "Asia/Ho_Chi_Minh" });
      const filename = partnerName.replace(/[\\/:*?"<>|\p{Cc}\p{Cf}]/gu, "-").slice(0, 70);
      link.download = `hieu-suat-${filename}-${stamp}.xlsx`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (failure) {
      if (!controller.signal.aborted) setError(String(failure));
    } finally { setBusy(false); }
  }
  return <div className="partner-report-export">
    <Space wrap>
      {items.length > 1 && <Select mode="multiple" className="partner-report-engagements" allowClear showSearch
        optionFilterProp="label" maxTagCount={1} maxTagTextLength={20}
        maxTagPlaceholder={(hidden) => `+${hidden.length}`} disabled={busy} data-testid="partner-performance-engagements"
        aria-label={translate("Đợt giao trong báo cáo Excel")} placeholder={translate("Tất cả đợt giao")}
        value={selected.map((item) => item.id)} onChange={setChosen}
        options={items.map((item) => ({ value: item.id, label: `${item.dataset_name} · #${item.id}` }))} />}
      <span className="partner-report-label">{translate("Kỳ hoạt động")}</span>
      <Select aria-label={translate("Kỳ hoạt động trong báo cáo Excel")} data-testid="partner-performance-period" value={days}
        disabled={busy} onChange={setDays} options={[
          { value: 1, label: translate("24 giờ") }, { value: 7, label: translate("7 ngày") },
          { value: 30, label: translate("30 ngày") }, { value: 90, label: translate("90 ngày") },
        ]} />
      <Button icon={<FileExcelOutlined />} loading={busy} data-testid="partner-performance-export"
        onClick={() => { void download(); }}>{translate("Xuất Excel")}</Button>
    </Space>
    {error && <Alert type="error" showIcon message={translate("Chưa xuất được Excel")} description={error}
      data-testid="partner-performance-export-error" />}
  </div>;
}
