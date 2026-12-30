// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import React, { useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import {
    Button, Modal, message, Space, Tag,
} from 'antd';
import { CheckOutlined, SendOutlined, UndoOutlined } from '@ant-design/icons';
import { JobStage, JobState } from 'cvat-core-wrapper';
import { CombinedState } from 'reducers';
import { saveAnnotationsAsync } from 'actions/annotation-actions';
import { updateJobAsync } from 'actions/jobs-actions';
import useCVATFrameReview from 'components/dataset-hub/components/useCVATFrameReview';
import { jobStepLabel } from 'components/dataset-hub/pages/job-steps';

export default function JobReviewButtons(): JSX.Element | null {
    const dispatch = useDispatch();
    const job = useSelector((state: CombinedState) => state.annotation.job.instance);
    const user = useSelector((state: CombinedState) => state.auth.user);
    const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
    const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
    const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
    const [busy, setBusy] = useState(false);
    const frameReview = useCVATFrameReview();
    if (!job) return null;
    const current = job.twoLevelReview ? frameReview.data : { job_stage: job.stage, job_state: job.state };
    if (!current) return null;
    const currentStage = current.job_stage;
    const currentState = current.job_state;
    const approved = currentStage === JobStage.ACCEPTANCE && currentState === JobState.COMPLETED;
    const pending = currentStage !== JobStage.ANNOTATION && !approved;
    const disabled = busy || saving || !!preview || (job.twoLevelReview && frameReview.isFetching);
    const administrator = user?.isSuperuser || user?.accountType === 'admin_hub';
    // A dataset editor in the acceptance pool decides the acceptance jobs they hold, as an administrator does.
    const acceptor = administrator || !!frameReview.data?.can_accept;
    const canReview = job.twoLevelReview ? acceptor || frameReview.data?.can_review : job.canReview;

    // Without a second level the reviewer closes the job, so nothing waits for acceptance.
    const waiting = job.twoLevelReview ?
        jobStepLabel({ stage: currentStage, state: currentState }, !!frameReview.data?.partner) :
        translate('Chờ reviewer');
    const openIssues = frameReview.data?.open_issues.length ?? 0;
    const explanation = (stage: JobStage, state: JobState): string => {
        if (state === JobState.REJECTED && job.twoLevelReview) return translate('Trả cả job về sửa và tính một lượt reject cho annotator đang nhận job này. Khi chạm ngưỡng, reviewer chọn người nhận thay thế.');
        if (currentStage === JobStage.ACCEPTANCE && stage === JobStage.VALIDATION) {
            return formatMessage('Job quay về cho đối tác duyệt và sửa, kèm {0} báo lỗi chưa xử lý. Sau bước này bạn không sửa nhãn của job được nữa, nên hãy lưu trước các thay đổi đang làm.', [String(openIssues)]);
        }
        return translate('Chuyển job sang bước tiếp theo. Hãy lưu các thay đổi nhãn trước khi gửi duyệt.');
    };

    const transition = (title: string, stage: JobStage, state: JobState): void => {
        Modal.confirm({
            title,
            content: explanation(stage, state),
            okText: translate('Xác nhận'),
            okButtonProps: { id: 'job-review-confirm' },
            cancelText: translate('Hủy'),
            onOk: async (): Promise<void> => {
                setBusy(true);
                try {
                    if (currentStage !== JobStage.ACCEPTANCE) await dispatch(saveAnnotationsAsync());
                    await dispatch(updateJobAsync(job, {
                        stage,
                        state,
                        ...(state === JobState.REJECTED && job.twoLevelReview ? { hub_rejected_frames: [frame] } : {}),
                    }));
                    message.success(title);
                } catch (error) {
                    message.error(formatMessage('Không thể chuyển trạng thái job #{0}: {1}', [String(job.id), String(String(error))]));
                    throw error;
                } finally {
                    setBusy(false);
                }
            },
        });
    };

    return (
        <Space size={6} className='cvat-job-review-controls' data-testid='job-review-controls'>
            {approved && <Tag color='success'>{translate('Đã nghiệm thu')}</Tag>}
            {pending && <Tag color='processing'>{waiting}</Tag>}
            {currentState === JobState.REJECTED && <Tag color='warning'>{translate('Cần sửa')}</Tag>}
            {currentStage === JobStage.ANNOTATION && (
                job.assignee?.id === user?.id || (!job.twoLevelReview && job.canReview)
            ) && (
                <Button size='small' icon={<SendOutlined />} disabled={disabled} data-testid='job-submit-review'
                    onClick={() => transition(translate('Gửi job để duyệt'), JobStage.VALIDATION, JobState.NEW)}>{translate('Gửi duyệt')}</Button>
            )}
            {canReview && pending && (!job.twoLevelReview || acceptor) && !(
                job.twoLevelReview && currentStage === JobStage.VALIDATION
            ) && (
                <Button size='small' icon={<CheckOutlined />} disabled={disabled} data-testid='job-approve'
                    onClick={() => transition(translate('Nghiệm thu job'), JobStage.ACCEPTANCE, JobState.COMPLETED)}>{translate('Nghiệm thu')}</Button>
            )}
            {acceptor && job.twoLevelReview && currentStage === JobStage.ACCEPTANCE && (
                <Button size='small' disabled={disabled} data-testid='job-reopen-review'
                    onClick={() => transition(translate('Yêu cầu review lại'), JobStage.VALIDATION, JobState.NEW)}>{translate('Review lại')}</Button>
            )}
            {canReview && (pending || approved) && !job.twoLevelReview && (
                <Button size='small' icon={<UndoOutlined />} disabled={disabled} data-testid='job-request-changes'
                    onClick={() => transition(translate('Trả job về để sửa'), JobStage.ANNOTATION, JobState.REJECTED)}>{translate('Yêu cầu sửa')}</Button>
            )}
        </Space>
    );
}
