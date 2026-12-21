// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { formatMessage, translate, type Message } from 'i18n';
import React from 'react';
import Result from 'antd/lib/result';
import Button from 'antd/lib/button';
import { useHistory } from 'react-router-dom';
import type { SubmittedJob } from 'components/dataset-hub/api/errors';

function useReturnButton(fallbackPath: string): () => void {
    const history = useHistory();
    const handleReturn = (): void => {
        if (history.length > 2) {
            history.goBack();
        } else {
            history.push(fallbackPath);
        }
    };
    return handleReturn;
}

export const JobNotFoundComponent = React.memo((): JSX.Element => {
    const handleReturn = useReturnButton('/jobs');
    return (
        <Result
            className='cvat-not-found'
            status='404'
            title={translate('Sorry, but this job was not found')}
            subTitle={translate('Please, be sure information you tried to get exist and you have access')}
            extra={<Button type='primary' onClick={handleReturn}>{translate('Return to Previous Page')}</Button>}
        />
    );
});

const submittedTitles: Record<SubmittedJob, Message> = {
    review: 'Job #{0} đang chờ duyệt',
    acceptance: 'Job #{0} đang chờ nghiệm thu',
    accepted: 'Job #{0} đã được nghiệm thu',
};

export const JobSubmittedComponent = React.memo(({ jobID, submitted }: { jobID: number; submitted: SubmittedJob }): JSX.Element => {
    const handleReturn = useReturnButton('/jobs');
    return (
        <Result
            className='cvat-job-submitted'
            status={submitted === 'accepted' ? 'success' : 'info'}
            title={formatMessage(submittedTitles[submitted], [String(jobID)])}
            subTitle={translate(submitted === 'accepted' ?
                'Job này đã xong, bạn không cần làm gì thêm.' :
                'Bạn đã nộp job này nên hiện chưa mở lại được. Nếu cần sửa, job sẽ được trả về cho bạn kèm thông báo, khi đó bạn mở và sửa như bình thường.')}
            extra={<Button type='primary' onClick={handleReturn}>{translate('Return to Previous Page')}</Button>}
        />
    );
});

export const TaskNotFoundComponent = React.memo((): JSX.Element => {
    const handleReturn = useReturnButton('/tasks');
    return (
        <Result
            className='cvat-not-found'
            status='404'
            title={translate('There was something wrong during getting the task')}
            subTitle={translate('Please, be sure information you tried to get exist and you have access')}
            extra={<Button type='primary' onClick={handleReturn}>{translate('Return to Previous Page')}</Button>}
        />
    );
});

export const ProjectNotFoundComponent = React.memo((): JSX.Element => {
    const handleReturn = useReturnButton('/projects');
    return (
        <Result
            className='cvat-not-found'
            status='404'
            title={translate('There was something wrong during getting the project')}
            subTitle={translate('Please, be sure, that information you tried to get exist and you are eligible to access it')}
            extra={<Button type='primary' onClick={handleReturn}>{translate('Return to Previous Page')}</Button>}
        />
    );
});

export const CloudStorageNotFoundComponent = React.memo((): JSX.Element => {
    const handleReturn = useReturnButton('/cloudstorages');
    return (
        <Result
            className='cvat-not-found'
            status='404'
            title={translate('Sorry, but the requested cloud storage was not found')}
            subTitle={translate('Please, be sure id you requested exists and you have appropriate permissions')}
            extra={<Button type='primary' onClick={handleReturn}>{translate('Return to Previous Page')}</Button>}
        />
    );
});
