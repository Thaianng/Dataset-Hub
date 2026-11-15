import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useDispatch, useSelector } from "react-redux";
import {
  Alert, Button, Input, Modal, Space, Tag,
} from "antd";
import type { CombinedState } from "reducers";
import { changeFrameAsync } from "actions/annotation-actions";
import { updateJobAsync } from "actions/jobs-actions";
import { JobStage, JobState } from "cvat-core-wrapper";
import { getFrameReview, saveFrameReview } from "../api/client";

export default function CVATFrameReview(): JSX.Element | null {
  const dispatch = useDispatch();
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
  const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
  const user = useSelector((state: CombinedState) => state.auth.user?.id);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const query = useQuery({
    queryKey: ["frame-review", user, job?.id, frame, job?.stage, job?.state, saving],
    queryFn: ({ signal }) => getFrameReview(job!.id, frame, signal),
    enabled: !!job?.twoLevelReview && !saving,
    staleTime: 0,
  });
  if (!job?.twoLevelReview) return null;
  const review = query.data;
  const disabled = busy || saving || !!preview || query.isFetching;
  async function decide(action: "accepted" | "rejected" | "approve_all"): Promise<void> {
    if (!job || !review) return;
    if (job.annotations.hasUnsavedChanges()) { setError("Lưu nhãn trước khi duyệt ảnh."); return; }
    setBusy(true); setError(null);
    try { await saveFrameReview(job.id, frame, review.revision, action, reason); setReason(""); await query.refetch(); } catch (failure) { setError(String(failure)); await query.refetch(); } finally { setBusy(false); }
  }
  async function complete(): Promise<void> {
    if (!job || !review) return;
    if (job.annotations.hasUnsavedChanges()) { setError("Lưu nhãn trước khi kết thúc lượt duyệt."); return; }
    setBusy(true); setError(null);
    try {
      await dispatch(updateJobAsync(job, review.rejected.length ? {
        stage: JobStage.ANNOTATION, state: JobState.REJECTED, hub_rejected_frames: review.rejected,
      } : { stage: JobStage.ACCEPTANCE, state: JobState.NEW }));
      await query.refetch();
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  return <div data-testid="cvat-frame-review" style={{ display: "grid", gap: 12, maxWidth: 360 }}>
    {(error || query.error) && <Alert type="error" message={error ?? String(query.error)} showIcon />}
    {review && <>
      <Space wrap><Tag color={review.status === "accepted" ? "green" : review.status === "rejected" ? "red" : "default"}>
        {review.status === "accepted" ? "Ảnh đã duyệt" : review.status === "rejected" ? "Ảnh cần sửa" : "Ảnh chưa duyệt"}</Tag>
      <span>{review.accepted}/{review.total} đạt · {review.rejected.length} cần sửa</span></Space>
      {review.reason && <Alert type="warning" message={review.reason} />}
      {review.history.length > 0 && <details><summary>Lịch sử duyệt ảnh</summary><ul>
        {review.history.map((event) => <li key={event.id}><strong>{event.actor}</strong> · {
          event.decision === "accepted" ? "Duyệt" : event.decision === "rejected" ? "Từ chối" : "Nhãn thay đổi"}
        <br />{new Date(event.at).toLocaleString("vi-VN")}{event.reason && <p>{event.reason}</p>}</li>)}
      </ul></details>}
      {review.can_review && <>
        <Input.TextArea key={`${job.id}:${frame}`} aria-label="Lý do từ chối ảnh" data-testid="frame-review-reason"
          rows={2} value={reason} maxLength={4000} placeholder="Lý do cần sửa" onChange={(event) => setReason(event.target.value)} />
        <Space wrap><Button type="primary" disabled={disabled} data-testid="frame-review-accept" onClick={() => { void decide("accepted"); }}>Duyệt ảnh</Button>
          <Button danger disabled={disabled || !reason.trim()} data-testid="frame-review-reject" onClick={() => { void decide("rejected"); }}>Từ chối ảnh</Button>
          <Button disabled={disabled || !review.pending.some((item) => item !== frame)} data-testid="frame-review-next"
            onClick={() => { setReason(""); dispatch(changeFrameAsync(review.pending.find((item) => item > frame) ?? review.pending.find((item) => item !== frame)!)); }}>Ảnh chưa duyệt</Button></Space>
        <Button disabled={disabled || review.pending.length > 0} data-testid="frame-review-finish" onClick={() => { void complete(); }}>
          {review.rejected.length ? "Trả các ảnh lỗi về sửa" : "Chuyển admin nghiệm thu"}</Button>
        {review.can_approve_all && <Button disabled={disabled} data-testid="frame-review-approve-all" onClick={() => Modal.confirm({
          title: "Duyệt tất cả ảnh trong job?",
          content: "Thao tác của admin được ghi vào lịch sử duyệt từng ảnh.",
          onOk: () => decide("approve_all"),
        })}>Admin: duyệt toàn bộ</Button>}
      </>}
    </>}
  </div>;
}
