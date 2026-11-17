import { useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import {
  Alert, Button, Modal, Select, Space, Tag,
} from "antd";
import { LeftOutlined, RightOutlined } from "@ant-design/icons";
import { changeFrameAsync } from "actions/annotation-actions";
import type { CombinedState } from "reducers";
import { updateJobAsync } from "actions/jobs-actions";
import { JobStage, JobState } from "cvat-core-wrapper";
import { saveFrameReview } from "../api/client";
import useCVATFrameReview from "./useCVATFrameReview";

export default function CVATFrameReview(): JSX.Element | null {
  const dispatch = useDispatch();
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
  const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
  const issueFetching = useSelector((state: CombinedState) => state.review.fetching.issueId);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const query = useCVATFrameReview();
  if (!job?.twoLevelReview) return null;
  const review = query.data;
  const disabled = busy || saving || !!preview || query.isFetching || issueFetching !== null;
  const frameIssues = review?.open_issues.filter((issue) => issue.frame === frame) ?? [];
  const previousRejected = review?.rejected.filter((number) => number < frame).at(-1);
  const nextRejected = review?.rejected.find((number) => number > frame);
  async function decide(action: "accepted" | "rejected" | "approve_all"): Promise<void> {
    if (!job || !review) return;
    if (job.annotations.hasUnsavedChanges()) { setError("Lưu nhãn trước khi duyệt ảnh."); return; }
    setBusy(true); setError(null);
    try {
      const result = await saveFrameReview(job.id, frame, review.revision, action);
      if (!result.pending.length) {
        await dispatch(updateJobAsync(job, result.rejected.length ? {
          stage: JobStage.ANNOTATION, state: JobState.REJECTED, hub_rejected_frames: result.rejected,
        } : { stage: JobStage.ACCEPTANCE, state: JobState.NEW }));
      }
      await query.refetch();
    } catch (failure) { setError(String(failure)); await query.refetch(); } finally { setBusy(false); }
  }
  return <div data-testid="cvat-frame-review" style={{ display: "grid", gap: 12, maxWidth: 360 }}>
    {(error || query.error) && <Alert type="error" message={error ?? String(query.error)} showIcon />}
    {review && <>
      <Space wrap><Tag color={review.status === "accepted" ? "green" : review.status === "rejected" ? "red" : "default"}>
        {review.status === "accepted" ? "Ảnh đã duyệt" : review.status === "rejected" ? "Ảnh cần sửa" : "Ảnh chưa duyệt"}</Tag>
      <span>{review.accepted}/{review.total} đạt · {review.rejected.length} cần sửa</span></Space>
      <Space.Compact block>
        <Button icon={<LeftOutlined />} aria-label="Ảnh bị từ chối trước" data-testid="frame-rejected-previous"
          disabled={disabled || previousRejected === undefined}
          onClick={() => { if (previousRejected !== undefined) dispatch(changeFrameAsync(previousRejected)); }} />
        <Select style={{ flex: 1, minWidth: 0 }} aria-label="Nhảy đến ảnh bị từ chối" data-testid="frame-rejected-select"
          placeholder="Ảnh bị từ chối" disabled={disabled || !review.rejected.length}
          value={review.rejected.includes(frame) ? frame : undefined}
          options={review.rejected.map((number) => ({ value: number, label: `Frame ${number}` }))}
          optionRender={(option) => <span data-testid={`frame-rejected-option-${option.value}`}>Frame {option.value}</span>}
          onChange={(number: number) => dispatch(changeFrameAsync(number))} />
        <Button icon={<RightOutlined />} aria-label="Ảnh bị từ chối tiếp theo" data-testid="frame-rejected-next"
          disabled={disabled || nextRejected === undefined}
          onClick={() => { if (nextRejected !== undefined) dispatch(changeFrameAsync(nextRejected)); }} />
      </Space.Compact>
      {frameIssues.length > 0 && <Alert type="warning" showIcon data-testid="frame-review-open-issues"
        message={`Cần xử lý ${frameIssues.length} issue trước khi duyệt ảnh`} />}
      {review.reason && <Alert type="warning" message={review.reason} />}
      {review.history.length > 0 && <details><summary>Lịch sử duyệt ảnh</summary><ul>
        {review.history.map((event) => <li key={event.id}><strong>{event.actor}</strong> · {
          event.decision === "accepted" ? "Duyệt" : event.decision === "rejected" ? "Từ chối" : "Yêu cầu duyệt lại"}
        <br />{new Date(event.at).toLocaleString("vi-VN")}{event.reason && <p>{event.reason}</p>}</li>)}
      </ul></details>}
      {review.can_review && <>
        <Space wrap><Button type="primary" disabled={disabled || frameIssues.length > 0} data-testid="frame-review-accept" onClick={() => { void decide("accepted"); }}>Duyệt ảnh</Button>
          <Button danger disabled={disabled || !frameIssues.length} data-testid="frame-review-reject" onClick={() => { void decide("rejected"); }}>Từ chối ảnh</Button></Space>
        {review.can_approve_all && <Button disabled={disabled || review.open_issues.length > 0} data-testid="frame-review-approve-all" onClick={() => Modal.confirm({
          title: "Duyệt tất cả ảnh trong job?",
          content: "Thao tác của admin được ghi vào lịch sử duyệt từng ảnh.",
          okButtonProps: { id: "frame-review-approve-all-confirm" },
          onOk: () => decide("approve_all"),
        })}>Admin: duyệt toàn bộ</Button>}
      </>}
    </>}
  </div>;
}
