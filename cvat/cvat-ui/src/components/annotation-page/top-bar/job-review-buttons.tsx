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

export default function JobReviewButtons(): JSX.Element | null {
    const dispatch = useDispatch();
    const job = useSelector((state: CombinedState) => state.annotation.job.instance);
    const user = useSelector((state: CombinedState) => state.auth.user);
    const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
    const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
    const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
    const [busy, setBusy] = useState(false);
    if (!job) return null;
    const approved = job.stage === JobStage.ACCEPTANCE && job.state === JobState.COMPLETED;
    const pending = job.stage !== JobStage.ANNOTATION && !approved;
    const disabled = busy || saving || !!preview;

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
                    if (job.stage !== JobStage.ACCEPTANCE) await dispatch(saveAnnotationsAsync());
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
            {pending && <Tag color='processing'>{job.stage === JobStage.ACCEPTANCE && job.twoLevelReview ? 'Chờ nghiệm thu' : 'Chờ reviewer'}</Tag>}
            {job.state === JobState.REJECTED && <Tag color='warning'>Cần sửa lại</Tag>}
            {job.stage === JobStage.ANNOTATION && (job.canReview || job.assignee?.id === user?.id) && (
                <Button size='small' icon={<SendOutlined />} disabled={disabled} data-testid='job-submit-review'
                    onClick={() => transition('Gửi job để duyệt', JobStage.VALIDATION, JobState.NEW)}>
                    Gửi duyệt
                </Button>
            )}
            {job.canReview && pending && !(job.twoLevelReview && job.stage === JobStage.VALIDATION) && (
                <Button size='small' icon={<CheckOutlined />} disabled={disabled} data-testid='job-approve'
                    onClick={() => transition(job.stage === JobStage.VALIDATION && job.twoLevelReview ? 'Chuyển nghiệm thu' : 'Nghiệm thu job', JobStage.ACCEPTANCE, job.stage === JobStage.VALIDATION && job.twoLevelReview ? JobState.NEW : JobState.COMPLETED)}>
                    {job.stage === JobStage.VALIDATION && job.twoLevelReview ? 'Chuyển nghiệm thu' : 'Nghiệm thu'}
                </Button>
            )}
            {job.canReview && job.twoLevelReview && job.stage === JobStage.ACCEPTANCE && (
                <Button size='small' disabled={disabled} data-testid='job-reopen-review'
                    onClick={() => transition('Yêu cầu review lại', JobStage.VALIDATION, JobState.NEW)}>Review lại</Button>
            )}
            {job.canReview && (pending || approved) && !job.twoLevelReview && (
                <Button size='small' icon={<UndoOutlined />} disabled={disabled} data-testid='job-request-changes'
                    onClick={() => transition('Trả job về để sửa', JobStage.ANNOTATION, JobState.REJECTED)}>
                    Yêu cầu sửa
                </Button>
            )}
        </Space>
    );
}
