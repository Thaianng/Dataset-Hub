// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import React, { useEffect, useRef, useState } from 'react';
import { useSelector, useDispatch } from 'react-redux';
import { shallowEqual } from 'utils/redux';
import Icon, {
    CheckSquareOutlined, CloseOutlined, DiffOutlined, InfoCircleOutlined,
} from '@ant-design/icons';
import Button from 'antd/lib/button';
import { Modal, Popover, Space } from 'antd';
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
import CVATHandoffCompare from 'components/dataset-hub/components/CVATHandoffCompare';
import CVATImageOrientation from 'components/dataset-hub/components/CVATImageOrientation';
import HubQueryProvider from 'components/dataset-hub/api/HubQueryProvider';
import JobReviewButtons from './job-review-buttons';
import './handoff-compare.scss';

const componentShortcuts = {
    SAVE_JOB: {
        name: translate('Save the job'),
        description: translate('Submit unsaved changes of annotations to the server'),
        sequences: ['ctrl+s'],
        scope: ShortcutScope.ANNOTATION_PAGE,
    },
};

registerComponentShortcuts(componentShortcuts);

function SaveAnnotationsButton(): React.JSX.Element {
    const dispatch = useDispatch();
    const cacheSession = useSelector((state: CombinedState) => `${state.auth.user?.id}:${state.annotation.job.instance?.id}`);
    const [reviewOpen, setReviewOpen] = useState(false);
    const [compareOpen, setCompareOpen] = useState(false);
    const reviewButton = useRef<HTMLButtonElement>(null);
    useEffect(() => { setReviewOpen(false); }, [cacheSession]);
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
            <CVATTooltip overlay={formatMessage('Save current changes {0}', [String(normKeyMap.SAVE_JOB)])}>
                <Button
                    type='link'
                    onClick={isSaving ? undefined : () => dispatch(saveAnnotationsAsync())}
                    className={isSaving ? 'cvat-annotation-header-save-button cvat-annotation-disabled-header-button' :
                        'cvat-annotation-header-save-button cvat-annotation-header-button'}
                >
                    <Icon component={SaveIcon} />
                    {isSaving ? translate('Saving...') : translate('Save')}
                </Button>
            </CVATTooltip>
            <Popover trigger={[]} open={reviewOpen} placement='bottomLeft' overlayClassName='cvat-review-popover' title={
                <Space style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span>{translate('Gán nhãn & duyệt ảnh')}</span>
                    <Button type='text' size='small' icon={<CloseOutlined />} data-testid='cvat-review-close'
                        aria-label={translate('Đóng bảng gán nhãn và duyệt ảnh')} onClick={() => {
                            setReviewOpen(false);
                            reviewButton.current?.focus();
                        }} />
                </Space>
            } content={
                <HubQueryProvider key={`review:${cacheSession}`}>
                    <Space direction='vertical' size={12} id='cvat-review-panel' data-testid='cvat-review-panel'>
                        <JobReviewButtons />
                        <CVATFrameProgress />
                        <CVATFrameReview key={frame} />
                    </Space>
                </HubQueryProvider>
            }>
                <Button ref={reviewButton} size='small' icon={<CheckSquareOutlined />} data-testid='cvat-review-menu'
                    type={reviewOpen ? 'primary' : 'default'} aria-expanded={reviewOpen} aria-controls='cvat-review-panel'
                    onClick={() => setReviewOpen(!reviewOpen)}>{translate('Duyệt')}</Button>
            </Popover>
            {taskId !== undefined && (
                <>
                    <Button size='small' icon={<DiffOutlined />} data-testid='cvat-handoff-open'
                        type={compareOpen ? 'primary' : 'default'} aria-expanded={compareOpen}
                        onClick={() => setCompareOpen(!compareOpen)}>{translate('So sánh bản giao')}</Button>
                    <Modal title={translate('So sánh với bản giao')} open={compareOpen} footer={null} destroyOnClose
                        width='min(1680px, 96vw)' style={{ top: 16 }} onCancel={() => setCompareOpen(false)}
                        rootClassName='cvat-handoff-modal'>
                        <HubQueryProvider key={`handoff:${cacheSession}`}>
                            <CVATHandoffCompare onSelect={() => setCompareOpen(false)} />
                        </HubQueryProvider>
                    </Modal>
                    <CVATImageOrientation />
                </>
            )}
            {!annotator && taskId !== undefined && (
                <Popover trigger='click' placement='bottomLeft' title={translate('Đồng bộ & lịch sử')} content={
                    <HubQueryProvider key={cacheSession}>
                        <Space direction='vertical'>
                            <CVATSyncBadge taskId={taskId} saving={isSaving} />
                            <CVATImageHistory key={filename} taskId={taskId} filename={filename} saving={isSaving} />
                        </Space>
                    </HubQueryProvider>
                }>
                    <Button size='small' icon={<InfoCircleOutlined />} aria-label={translate('Đồng bộ và lịch sử nhãn')}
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
