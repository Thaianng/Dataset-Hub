import { translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSelector } from "react-redux";
import { Button, Tooltip, message } from "antd";
import { CheckCircleOutlined, ExclamationCircleOutlined } from "@ant-design/icons";
import type { CombinedState } from "reducers";
import { confirmFrameProgress, getFrameProgress } from "../api/client";

export default function CVATFrameProgress(): JSX.Element | null {
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const user = useSelector((state: CombinedState) => state.auth.user?.id);
  const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
  const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
  const [busy, setBusy] = useState(false);
  const query = useQuery({
    queryKey: ["frame-progress", user, job?.id, frame],
    queryFn: ({ signal }) => getFrameProgress(job!.id, frame, signal),
    enabled: !!job && !saving,
    staleTime: 0,
  });
  if (!job || query.data === null) return null;
  const progress = query.data;
  const completed = progress?.status === "edited" || progress?.status === "confirmed";
  const hint = query.error ? String(query.error) : progress?.status === "unknown" ?
    translate("Job cũ chưa có đầy đủ tracking. Xác nhận sau khi kiểm tra ảnh; thao tác này không gửi duyệt job.") :
    translate("Xác nhận đã kiểm tra ảnh và giữ nguyên nhãn. Lưu chỉnh sửa trước khi xác nhận; thao tác này không gửi duyệt job.");

  async function confirm(): Promise<void> {
    if (!job || !progress) return;
    if (job.annotations.hasUnsavedChanges() || preview) {
      message.warning(translate("Hãy Save nhãn trước khi xác nhận đã kiểm tra ảnh.")); return;
    }
    if (!query.data?.can_confirm) return;
    setBusy(true);
    try {
      await confirmFrameProgress(job.id, frame, progress);
      await query.refetch();
    } catch (error) {
      message.error(String(error));
      await query.refetch();
    } finally {
      setBusy(false);
    }
  }

  return <Tooltip title={hint}><Button data-testid="cvat-frame-confirm" size="small"
    icon={query.error ? <ExclamationCircleOutlined /> : <CheckCircleOutlined />}
    loading={busy || query.isFetching} disabled={saving || !!preview || completed || !progress?.can_confirm}
    onClick={() => { void confirm(); }}>
    {query.error ? translate("Lỗi tiến độ") : progress?.status === "edited" ? translate("Đã sửa ảnh") : completed ? translate("Đã kiểm tra") : translate("Xác nhận ảnh")}
  </Button></Tooltip>;
}
