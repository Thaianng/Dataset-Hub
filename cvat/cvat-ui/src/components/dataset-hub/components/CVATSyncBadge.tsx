import { useEffect, useState } from "react";
import { Tooltip } from "antd";
import { CheckCircleOutlined, ExclamationCircleOutlined, SyncOutlined } from "@ant-design/icons";
import { getCVATSyncStatus } from "../api/client";
import type { CVATSyncStatus } from "../api/types";

export default function CVATSyncBadge({ taskId, saving }: { taskId: number; saving: boolean }) {
  const [status, setStatus] = useState<CVATSyncStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async (): Promise<void> => {
      try {
        const result = await getCVATSyncStatus(taskId);
        if (active) { setStatus(result); setError(null); }
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : String(reason));
      } finally {
        if (active) timer = setTimeout(() => void refresh(), 3000);
      }
    };
    void refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [taskId, saving]);
  if (!status && !error) return null;
  const failure = error || status?.error;
  const synced = !saving && status?.state === "synced";
  const detail = failure ? `${failure} Hệ thống đang tự thử lại.` :
    `Nhãn được tự đồng bộ về Dataset Hub sau khi Save. ${status?.approved_jobs}/${status?.total_jobs} job đã duyệt. Duyệt job bằng Acceptance → Completed trước khi chốt version.`;
  return <Tooltip title={detail} trigger={["hover", "focus"]}>
    <span role="status" aria-live="polite" tabIndex={0} data-testid={`cvat-sync-${taskId}`}
      style={{ display: "inline-flex", alignItems: "center", alignSelf: "center", gap: 6,
        height: 24, lineHeight: "24px", padding: "0 6px", flexShrink: 0, whiteSpace: "nowrap",
        fontSize: 12, color: failure ? "var(--color-destructive)" : "var(--color-muted-foreground)" }}>
      {failure ? <ExclamationCircleOutlined aria-hidden /> : synced ? <CheckCircleOutlined aria-hidden /> : <SyncOutlined aria-hidden />}
      {failure ? "Lỗi đồng bộ" : synced ? "Đã đồng bộ" : "Đang đồng bộ…"}
    </span>
  </Tooltip>;
}
