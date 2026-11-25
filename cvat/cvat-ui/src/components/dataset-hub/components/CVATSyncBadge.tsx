import { formatMessage, translate } from "i18n";
import { useEffect, useRef } from "react";
import { Tooltip } from "antd";
import { CheckCircleOutlined, ExclamationCircleOutlined, SyncOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSelector } from "react-redux";
import type { CombinedState } from "reducers";
import { getCVATSyncStatus } from "../api/client";

export default function CVATSyncBadge({ taskId, saving }: { taskId: number; saving: boolean }): React.JSX.Element {
  const userId = useSelector((state: CombinedState) => state.auth.user?.id);
  const client = useQueryClient();
  const previousSaving = useRef(saving);
  const statusQuery = useQuery({
    queryKey: ["cvat", userId, taskId, "sync"],
    queryFn: ({ signal }) => getCVATSyncStatus(taskId, signal),
    enabled: userId !== undefined,
    staleTime: 3000,
    // Every open annotation page polls this; only the save in progress here needs the fast pace.
    refetchInterval: (query) => (saving ? 3000 : query.state.status === "error" ||
      (query.state.data && query.state.data.state !== "synced") ? 10_000 : 30_000),
  });
  const status = statusQuery.data;
  const error = statusQuery.error?.message;
  useEffect(() => {
    if (previousSaving.current !== saving) {
      previousSaving.current = saving;
      void client.invalidateQueries({ queryKey: ["cvat", userId, taskId] });
    }
  }, [saving, client, userId, taskId]);
  if (!status && !error) return null;
  const failure = error || status?.error;
  const synced = !saving && status?.state === "synced";
  const detail = failure ? formatMessage("{0} Hệ thống đang tự thử lại.", [String(failure)]) :
    formatMessage("Nhãn được tự đồng bộ về Dataset Hub sau khi Save. {0}/{1} job đã nghiệm thu. Bản đang làm giữ nhãn nháp. Với đợt giao đối tác, phiên bản chỉ tự tạo sau khi admin nghiệm thu hết các job.", [String(status?.approved_jobs), String(status?.total_jobs)]);
  return <Tooltip title={detail} trigger={["hover", "focus"]}>
    <span role="status" aria-live="polite" tabIndex={0} data-testid={`cvat-sync-${taskId}`}
      style={{
        display: "inline-flex",
        alignItems: "center",
        alignSelf: "center",
        gap: 6,
        height: 24,
        lineHeight: "24px",
        padding: "0 6px",
        flexShrink: 0,
        whiteSpace: "nowrap",
        fontSize: 12,
        color: failure ? "var(--color-destructive)" : "var(--color-muted-foreground)",
      }}>
      {failure ? <ExclamationCircleOutlined aria-hidden /> : synced ? <CheckCircleOutlined aria-hidden /> :
        <SyncOutlined aria-hidden />}
      {failure ? translate("Lỗi đồng bộ") : synced ? translate("Đã đồng bộ") : translate("Đang đồng bộ…")}
    </span>
  </Tooltip>;
}
