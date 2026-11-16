// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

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
    const canReview = job.twoLevelReview ? administrator || frameReview.data?.can_review : job.canReview;

    const transition = (title: string, stage: JobStage, state: JobState): void => {
        Modal.confirm({
            title,
            content: state === JobState.REJECTED && job.twoLevelReview ? 'Trả cả job về sửa và tính một lượt reject cho annotator đang nhận job này. Khi chạm ngưỡng, reviewer chọn người nhận thay thế.' : 'Chuyển job sang bước tiếp theo. Hãy lưu các thay đổi nhãn trước khi gửi duyệt.',
            okText: 'Xác nhận',
            okButtonProps: { id: 'job-review-confirm' },
            cancelText: 'Hủy',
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
                    message.error(`Không thể chuyển trạng thái job #${job.id}: ${String(error)}`);
                    throw error;
                } finally {
                    setBusy(false);
                }
            },
        });
    };

    return (
        <Space size={6} className='cvat-job-review-controls' data-testid='job-review-controls'>
            {approved && <Tag color='success'>Đã duyệt</Tag>}
            {pending && <Tag color='processing'>{currentStage === JobStage.ACCEPTANCE && job.twoLevelReview ? 'Chờ nghiệm thu' : 'Chờ reviewer'}</Tag>}
            {currentState === JobState.REJECTED && <Tag color='warning'>Cần sửa lại</Tag>}
            {currentStage === JobStage.ANNOTATION && (
                job.assignee?.id === user?.id || (!job.twoLevelReview && job.canReview)
            ) && (
                <Button size='small' icon={<SendOutlined />} disabled={disabled} data-testid='job-submit-review'
                    onClick={() => transition('Gửi job để duyệt', JobStage.VALIDATION, JobState.NEW)}>
                    Gửi duyệt
                </Button>
            )}
            {canReview && pending && (!job.twoLevelReview || administrator) && !(
                job.twoLevelReview && currentStage === JobStage.VALIDATION
            ) && (
                <Button size='small' icon={<CheckOutlined />} disabled={disabled} data-testid='job-approve'
                    onClick={() => transition('Nghiệm thu job', JobStage.ACCEPTANCE, JobState.COMPLETED)}>
                    Nghiệm thu
                </Button>
            )}
            {administrator && canReview && job.twoLevelReview && currentStage === JobStage.ACCEPTANCE && (
                <Button size='small' disabled={disabled} data-testid='job-reopen-review'
                    onClick={() => transition('Yêu cầu review lại', JobStage.VALIDATION, JobState.NEW)}>Review lại</Button>
            )}
            {canReview && (pending || approved) && !job.twoLevelReview && (
                <Button size='small' icon={<UndoOutlined />} disabled={disabled} data-testid='job-request-changes'
                    onClick={() => transition('Trả job về để sửa', JobStage.ANNOTATION, JobState.REJECTED)}>
                    Yêu cầu sửa
                </Button>
            )}
        </Space>
    );
}
