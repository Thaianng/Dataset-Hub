import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import {
  Alert, Button, Input, Modal, Select, Space, Tag,
} from "antd";
import { LeftOutlined, RightOutlined } from "@ant-design/icons";
import { changeFrameAsync, changeWorkspaceAsync } from "actions/annotation-actions";
import { Workspace, type CombinedState } from "reducers";
import { updateJobAsync } from "actions/jobs-actions";
import { JobStage, JobState } from "cvat-core-wrapper";
import { saveFrameReview, type FrameReviewAction } from "../api/client";
import useCVATFrameReview from "./useCVATFrameReview";

export default function CVATFrameReview(): JSX.Element | null {
  const dispatch = useDispatch();
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
  const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
  const issueFetching = useSelector((state: CombinedState) => state.review.fetching.issueId);
  const workspace = useSelector((state: CombinedState) => state.annotation.workspace);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [returning, setReturning] = useState(false);
  const [returnReason, setReturnReason] = useState("");
  const query = useCVATFrameReview();
  if (!job?.twoLevelReview) return null;
  const review = query.data;
  const disabled = busy || saving || !!preview || query.isFetching || issueFetching !== null;
  const frameIssues = review?.open_issues.filter((issue) => issue.frame === frame) ?? [];
  const previousRejected = review?.rejected.filter((number) => number < frame).at(-1);
  const nextRejected = review?.rejected.find((number) => number > frame);
  async function decide(action: FrameReviewAction, reason = ""): Promise<void> {
    if (!job || !review) return;
    if (job.annotations.hasUnsavedChanges()) { setError(translate("Lưu nhãn trước khi duyệt ảnh.")); return; }
    setBusy(true); setError(null);
    try {
      const result = await saveFrameReview(job.id, frame, review.revision, action, reason);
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
        {review.status === "accepted" ? translate("Ảnh đã duyệt") : review.status === "rejected" ? translate("Ảnh cần sửa") : translate("Ảnh chưa duyệt")}</Tag>
      <span>{review.accepted}/{review.total}{` ${translate("đạt ·")} `}{review.rejected.length}{` ${translate("cần sửa")}`}</span></Space>
      <Space.Compact block>
        <Button icon={<LeftOutlined />} aria-label={translate("Ảnh bị từ chối trước")} data-testid="frame-rejected-previous"
          disabled={disabled || previousRejected === undefined}
          onClick={() => { if (previousRejected !== undefined) dispatch(changeFrameAsync(previousRejected)); }} />
        <Select style={{ flex: 1, minWidth: 0 }} aria-label={translate("Nhảy đến ảnh bị từ chối")} data-testid="frame-rejected-select"
          placeholder={translate("Ảnh bị từ chối")} disabled={disabled || !review.rejected.length}
          value={review.rejected.includes(frame) ? frame : undefined}
          options={review.rejected.map((number) => ({ value: number, label: formatMessage("Frame {0}", [String(number)]) }))}
          optionRender={(option) => <span data-testid={`frame-rejected-option-${option.value}`}>{`${translate("Frame")} `}{option.value}</span>}
          onChange={(number: number) => dispatch(changeFrameAsync(number))} />
        <Button icon={<RightOutlined />} aria-label={translate("Ảnh bị từ chối tiếp theo")} data-testid="frame-rejected-next"
          disabled={disabled || nextRejected === undefined}
          onClick={() => { if (nextRejected !== undefined) dispatch(changeFrameAsync(nextRejected)); }} />
      </Space.Compact>
      {review.job_stage === JobStage.ACCEPTANCE && review.job_state !== JobState.COMPLETED && (
        review.can_accept || review.open_issues.length > 0) && <Alert type={review.open_issues.length ? "warning" : "info"} showIcon
        data-testid="acceptance-issue-note"
        message={review.open_issues.length ?
          formatMessage("Còn {0} báo lỗi chưa xử lý nên chưa nghiệm thu được", [String(review.open_issues.length)]) :
          translate("Báo lỗi ở bước này chỉ là ghi chú, job vẫn ở lại với bạn")}
        description={translate("Sửa được thì sửa nhãn, bấm Lưu rồi đánh dấu báo lỗi đã xử lý. Cần đối tác sửa thì bấm Duyệt lại, các báo lỗi còn mở sẽ được gửi kèm.")} />}
      {frameIssues.length > 0 && review.job_stage !== JobStage.ACCEPTANCE && <Alert type="warning" showIcon data-testid="frame-review-open-issues"
        message={formatMessage("Cần xử lý {0} issue trước khi duyệt ảnh", [String(frameIssues.length)])} />}
      {review.reason && <Alert type="warning" message={review.reason} />}
      {review.history.length > 0 && <details><summary>{translate("Lịch sử duyệt ảnh")}</summary><ul>
        {review.history.map((event) => <li key={event.id}><strong>{event.actor}</strong> · {
          event.decision === "accepted" ? "Duyệt" : event.decision === "rejected" ? "Từ chối" :
            event.decision === "corrected" ? translate("Người duyệt sửa trực tiếp") : translate("Yêu cầu duyệt lại")}
        <br />{new Date(event.at).toLocaleString(intlLocale)}{event.reason && <p>{event.reason}</p>}</li>)}
      </ul></details>}
      {review.can_review && <>
        <Alert type="info" showIcon data-testid="frame-review-direct-edit"
          message={translate("Sai ít thì sửa luôn: sửa nhãn, bấm Lưu rồi Duyệt ảnh. Sai nhiều thì mở issue và Từ chối để trả người gán.")}
          action={workspace === Workspace.REVIEW ? <Button size="small" data-testid="frame-review-edit"
            onClick={() => dispatch(changeWorkspaceAsync(Workspace.STANDARD))}>{translate("Sửa nhãn trực tiếp")}</Button> : undefined} />
        <Space wrap><Button type="primary" disabled={disabled || frameIssues.length > 0} data-testid="frame-review-accept" onClick={() => { void decide("accepted"); }}>{translate("Duyệt ảnh")}</Button>
          <Button danger disabled={disabled || !frameIssues.length} data-testid="frame-review-reject" onClick={() => { void decide("rejected"); }}>{translate("Từ chối ảnh")}</Button>
          <Button danger type="dashed" disabled={disabled} data-testid="frame-review-return-job"
            onClick={() => { setReturnReason(""); setReturning(true); }}>{translate("Trả cả job")}</Button></Space>
        <Modal open={returning} title={translate("Trả cả job về cho người gán nhãn?")}
          okText={translate("Trả cả job")} okButtonProps={{ danger: true, disabled: !returnReason.trim(), id: "frame-review-return-job-confirm" }}
          cancelText={translate("Hủy")} confirmLoading={busy} onCancel={() => setReturning(false)}
          onOk={async () => { await decide("reject_all", returnReason.trim()); setReturning(false); }}>
          <p>{translate("Mọi ảnh trong job được đánh dấu cần sửa với cùng lý do này, không cần mở issue từng ảnh. Job tính một lượt reject cho người gán nhãn.")}</p>
          <Input.TextArea autoFocus rows={4} maxLength={2000} showCount value={returnReason} data-testid="frame-review-return-job-reason"
            placeholder={translate("Mô tả cần sửa gì, ví dụ: thiếu box chữ viết tay ở hầu hết các trang")}
            onChange={(event) => setReturnReason(event.target.value)} />
        </Modal>
        {review.can_approve_all && <Button disabled={disabled || review.open_issues.length > 0} data-testid="frame-review-approve-all" onClick={() => Modal.confirm({
          title: translate("Duyệt tất cả ảnh trong job?"),
          content: translate("Thao tác của admin được ghi vào lịch sử duyệt từng ảnh."),
          okButtonProps: { id: "frame-review-approve-all-confirm" },
          onOk: () => decide("approve_all"),
        })}>{translate("Admin: duyệt toàn bộ")}</Button>}
      </>}
    </>}
  </div>;
}
