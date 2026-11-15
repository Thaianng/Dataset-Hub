// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React from 'react';
import { useSelector, useDispatch } from 'react-redux';
import { shallowEqual } from 'utils/redux';
import Icon, { CheckSquareOutlined, InfoCircleOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import { Popover, Space } from 'antd';
import CVATFrameReview from 'components/dataset-hub/components/CVATFrameReview';

import { CombinedState } from 'reducers';
import { registerComponentShortcuts } from 'actions/shortcuts-actions';
import CVATTooltip from 'components/common/cvat-tooltip';
import GlobalHotKeys from 'utils/mousetrap-react';
import { ShortcutScope } from 'utils/enums';
import { subKeyMap } from 'utils/component-subkeymap';
import { saveAnnotationsAsync } from 'actions/annotation-actions';
import { SaveIcon } from 'icons';
import CVATSyncBadge from 'components/dataset-hub/components/CVATSyncBadge';
import CVATImageHistory from 'components/dataset-hub/components/CVATImageHistory';
import CVATFrameProgress from 'components/dataset-hub/components/CVATFrameProgress';
import HubQueryProvider from 'components/dataset-hub/api/HubQueryProvider';
import JobReviewButtons from './job-review-buttons';

const componentShortcuts = {
    SAVE_JOB: {
        name: 'Save the job',
        description: 'Submit unsaved changes of annotations to the server',
        sequences: ['ctrl+s'],
        scope: ShortcutScope.ANNOTATION_PAGE,
    },
};

registerComponentShortcuts(componentShortcuts);

function SaveAnnotationsButton(): React.JSX.Element {
    const dispatch = useDispatch();
    const cacheSession = useSelector((state: CombinedState) => `${state.auth.user?.id}:${state.annotation.job.instance?.id}`);
    const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
    const annotator = useSelector((state: CombinedState) => state.auth.user?.accountType === 'annotator');
    const {
        isSaving, keyMap, normKeyMap, taskId, filename,
    } = useSelector((state: CombinedState) => ({
        filename: state.annotation.player.frame.filename,
        taskId: state.annotation.job.instance?.taskId,
        isSaving: state.annotation.annotations.saving.uploading,
        keyMap: state.shortcuts.keyMap,
        normKeyMap: state.shortcuts.normalizedKeyMap,
    }), shallowEqual);

    const handlers: Record<keyof typeof componentShortcuts, (event?: KeyboardEvent) => void> = {
        SAVE_JOB: (event: KeyboardEvent | undefined) => {
            event?.preventDefault();
            if (!isSaving) {
                dispatch(saveAnnotationsAsync());
            }
        },
    };

    return (
        <>
            <GlobalHotKeys keyMap={subKeyMap(componentShortcuts, keyMap)} handlers={handlers} />
            <CVATTooltip overlay={`Save current changes ${normKeyMap.SAVE_JOB}`}>
                <Button
                    type='link'
                    onClick={isSaving ? undefined : () => dispatch(saveAnnotationsAsync())}
                    className={isSaving ? 'cvat-annotation-header-save-button cvat-annotation-disabled-header-button' :
                        'cvat-annotation-header-save-button cvat-annotation-header-button'}
                >
                    <Icon component={SaveIcon} />
                    {isSaving ? 'Saving...' : 'Save'}
                </Button>
            </CVATTooltip>
            <Popover trigger='click' placement='bottomLeft' title='Gán nhãn & duyệt ảnh' content={
                <HubQueryProvider key={`review:${cacheSession}`}>
                    <Space direction='vertical' size={12}>
                        <JobReviewButtons />
                        <CVATFrameProgress />
                        <CVATFrameReview key={frame} />
                    </Space>
                </HubQueryProvider>
            }>
                <Button size='small' icon={<CheckSquareOutlined />} data-testid='cvat-review-menu'>Duyệt</Button>
            </Popover>
            {!annotator && taskId !== undefined && (
                <Popover trigger='click' placement='bottomLeft' title='Đồng bộ & lịch sử' content={
                    <HubQueryProvider key={cacheSession}>
                        <Space direction='vertical'>
                            <CVATSyncBadge taskId={taskId} saving={isSaving} />
                            <CVATImageHistory key={filename} taskId={taskId} filename={filename} saving={isSaving} />
                        </Space>
                    </HubQueryProvider>
                }>
                    <Button size='small' icon={<InfoCircleOutlined />} aria-label='Đồng bộ và lịch sử nhãn'
                        data-testid='cvat-label-info-menu' />
                </Popover>
            )}
        </>
    );
}

function SaveAnnotationsButtonWrap(): JSX.Element {
    const overrides = useSelector(
        (state: CombinedState) => state.plugins.overridableComponents.annotationPage.header.saveAnnotationButton,
    );

    if (overrides.length) {
        const [Component] = overrides.slice(-1);
        return <Component />;
    }

    return <SaveAnnotationsButton />;
}

export default React.memo(SaveAnnotationsButtonWrap);
