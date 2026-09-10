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
    const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
    const loading = useSelector((state: CombinedState) => state.annotation.historyPreview?.loading);
    const [busy, setBusy] = useState(false);
    if (!job) return null;
    const approved = job.stage === JobStage.ACCEPTANCE && job.state === JobState.COMPLETED;
    const pending = job.stage !== JobStage.ANNOTATION && !approved;
    const disabled = busy || saving || loading;

    const transition = (title: string, stage: JobStage, state: JobState): void => {
        Modal.confirm({
            title,
            content: 'Nhãn của toàn bộ job sẽ được lưu trước khi chuyển trạng thái.',
            okText: 'Xác nhận',
            okButtonProps: { id: 'job-review-confirm' },
            cancelText: 'Hủy',
            onOk: async (): Promise<void> => {
                setBusy(true);
                try {
                    await dispatch(saveAnnotationsAsync());
                    await dispatch(updateJobAsync(job, { stage, state }));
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
            {pending && <Tag color='processing'>Chờ duyệt</Tag>}
            {job.state === JobState.REJECTED && <Tag color='warning'>Cần sửa lại</Tag>}
            {job.stage === JobStage.ANNOTATION && (job.canReview || job.assignee?.id === user?.id) && (
                <Button size='small' icon={<SendOutlined />} disabled={disabled} data-testid='job-submit-review'
                    onClick={() => transition('Gửi job để duyệt', JobStage.VALIDATION, JobState.NEW)}>
                    Gửi duyệt
                </Button>
            )}
            {job.canReview && pending && (
                <Button size='small' icon={<CheckOutlined />} disabled={disabled} data-testid='job-approve'
                    onClick={() => transition('Duyệt job', JobStage.ACCEPTANCE, JobState.COMPLETED)}>
                    Duyệt
                </Button>
            )}
            {job.canReview && (pending || approved) && (
                <Button size='small' icon={<UndoOutlined />} disabled={disabled} data-testid='job-request-changes'
                    onClick={() => transition('Trả job về để sửa', JobStage.ANNOTATION, JobState.REJECTED)}>
                    Yêu cầu sửa
                </Button>
            )}
        </Space>
    );
}
