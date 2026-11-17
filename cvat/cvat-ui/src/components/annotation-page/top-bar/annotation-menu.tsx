// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { translateValue } from 'i18n/values';
import { formatMessage, translate } from 'i18n';
import React, { useCallback, useEffect, useState } from 'react';
import { useSelector, useDispatch } from 'react-redux';
import { useHistory } from 'react-router';
import Modal from 'antd/lib/modal';
import Dropdown from 'antd/lib/dropdown';
import Button from 'antd/lib/button';
import message from 'antd/lib/message';
import Icon from '@ant-design/icons';
import { MenuProps } from 'antd/lib/menu';

import { MainMenuIcon } from 'icons';
import { Job, JobState } from 'cvat-core-wrapper';
import { usePlugins } from 'utils/hooks';

import { openAnnotationsActionModal } from 'components/annotation-page/annotations-actions/annotations-actions-modal';
import { CombinedState } from 'reducers';
import {
    finishCurrentJobAsync,
    removeAnnotationsAsync as removeAnnotationsAsyncAction,
} from 'actions/annotation-actions';
import { exportActions } from 'actions/export-actions';
import { importActions } from 'actions/import-actions';
import { updateJobAsync } from 'actions/jobs-actions';
import RemoveAnnotationsConfirm, { RemoveAnnotationsConfirmProps } from './remove-annotations-confirm';

export enum Actions {
    LOAD_JOB_ANNO = 'load_job_anno',
    EXPORT_JOB_DATASET = 'export_job_dataset',
    REMOVE_ANNOTATIONS = 'remove_annotations',
    RUN_ACTIONS = 'run_actions',
    OPEN_TASK = 'open_task',
    FINISH_JOB = 'finish_job',
}

interface Props {
    removeAnnotationsConfirmComponent?: React.ComponentType<RemoveAnnotationsConfirmProps>;
}

function AnnotationMenuComponent(props: Props): JSX.Element {
    const {
        removeAnnotationsConfirmComponent: RemoveAnnotationsConfirmComponent = RemoveAnnotationsConfirm,
    } = props;
    const dispatch = useDispatch();
    const history = useHistory();
    const jobInstance = useSelector((state: CombinedState) => state.annotation.job.instance as Job);
    const [jobState, setJobState] = useState(jobInstance.state);
    const [removeAnnotationsConfirmOpen, setRemoveAnnotationsConfirmOpen] = useState(false);
    const pluginActions = usePlugins(
        (state: CombinedState) => state.plugins.components.annotationPage.menuActions.items,
        { jobInstance },
    );
    const { stopFrame } = jobInstance;

    useEffect(() => {
        setJobState(jobInstance.state);
    }, [jobInstance.state]);

    const exportDataset = useCallback(() => {
        dispatch(exportActions.openExportDatasetModal(jobInstance));
    }, [jobInstance]);

    const finishJob = useCallback(() => {
        dispatch(finishCurrentJobAsync(() => {
            message.open({
                duration: 1,
                type: 'success',
                content: translate('You tagged the job as completed'),
                className: 'cvat-annotation-job-finished-success',
            });
        }));
    }, []);

    const openTask = useCallback(() => {
        history.push(`/tasks/${jobInstance.taskId}`);
    }, [jobInstance.taskId]);

    const uploadAnnotations = useCallback(() => {
        dispatch(importActions.openImportDatasetModal(jobInstance));
    }, [jobInstance]);

    const changeState = useCallback((state: JobState) => {
        dispatch(updateJobAsync(jobInstance, { state })).then(() => {
            message.info(translate('Job state updated'), 2);
        });
    }, [jobInstance]);

    const changeJobState = useCallback((state: JobState) => () => {
        Modal.confirm({
            title: translate('Would you like to update current job state?'),
            content: formatMessage('Job state will be switched to "{0}"', [translateValue(state)]),
            okText: translate('Continue'),
            cancelText: translate('Cancel'),
            className: 'cvat-modal-content-change-job-state',
            onOk: () => changeState(state),
        });
    }, [changeState]);

    const computeClassName = (menuItemState: string): string => {
        if (menuItemState === jobState) return 'cvat-submenu-current-job-state-item';
        return '';
    };

    const menuItems: [NonNullable<MenuProps['items']>[0], number][] = [];

    menuItems.push([{
        key: Actions.LOAD_JOB_ANNO,
        label: <span data-testid='annotation-import-open'>{translate('Upload annotations')}</span>,
        onClick: uploadAnnotations,
    }, 10]);

    menuItems.push([{
        key: Actions.EXPORT_JOB_DATASET,
        label: <span data-testid='annotation-export-open'>{translate('Export job dataset')}</span>,
        onClick: exportDataset,
    }, 20]);

    menuItems.push([{
        key: Actions.REMOVE_ANNOTATIONS,
        label: translate('Remove annotations'),
        onClick: () => setRemoveAnnotationsConfirmOpen(true),
    }, 30]);

    menuItems.push([{
        key: Actions.RUN_ACTIONS,
        label: translate('Run actions'),
        onClick: () => {
            openAnnotationsActionModal();
        },
    }, 40]);

    menuItems.push([{
        key: Actions.OPEN_TASK,
        label: translate('Open the task'),
        onClick: openTask,
    }, 50]);

    menuItems.push([{
        key: 'job-state-submenu',
        popupClassName: 'cvat-annotation-menu-job-state-submenu',
        label: translate('Change job state'),
        children: [{
            key: `state:${JobState.NEW}`,
            label: translateValue(JobState.NEW),
            className: computeClassName(JobState.NEW),
            onClick: changeJobState(JobState.NEW),
        }, {
            key: `state:${JobState.IN_PROGRESS}`,
            label: translateValue(JobState.IN_PROGRESS),
            className: computeClassName(JobState.IN_PROGRESS),
            onClick: changeJobState(JobState.IN_PROGRESS),
        }, {
            key: `state:${JobState.REJECTED}`,
            label: translateValue(JobState.REJECTED),
            className: computeClassName(JobState.REJECTED),
            onClick: changeJobState(JobState.REJECTED),
        }, {
            key: `state:${JobState.COMPLETED}`,
            label: translateValue(JobState.COMPLETED),
            className: computeClassName(JobState.COMPLETED),
            onClick: changeJobState(JobState.COMPLETED),
        }],
    }, 60]);

    menuItems.push([{
        key: Actions.FINISH_JOB,
        label: translate('Finish the job'),
        onClick: () => {
            Modal.confirm({
                title: translate('Would you like to finish the job?'),
                content: translate('It will save annotations and set the job state to "completed"'),
                okText: translate('Continue'),
                cancelText: translate('Cancel'),
                className: 'cvat-modal-content-finish-job',
                onOk: finishJob,
            });
        },
    }, 70]);

    menuItems.push(
        ...pluginActions.map(({ component: Component, weight }, index) => {
            const menuItem = Component({ key: index, targetProps: { jobInstance } });
            return [menuItem, weight] as [NonNullable<MenuProps['items']>[0], number];
        }),
    );

    const sortedMenuItems = [...menuItems].sort((menuItem1, menuItem2) => menuItem1[1] - menuItem2[1]);
    const finalMenuItems = sortedMenuItems.map((menuItem) => menuItem[0]);

    return (
        <>
            <RemoveAnnotationsConfirmComponent
                open={removeAnnotationsConfirmOpen}
                stopFrame={stopFrame}
                onClose={() => setRemoveAnnotationsConfirmOpen(false)}
                onRemove={(removeFrom, removeUpTo, removeOnlyKeyframes) => {
                    dispatch(removeAnnotationsAsyncAction(removeFrom, removeUpTo, removeOnlyKeyframes));
                }}
            />
            <Dropdown
                trigger={['click']}
                destroyPopupOnHide
                menu={{
                    items: finalMenuItems,
                    triggerSubMenuAction: 'click',
                    className: 'cvat-annotation-menu',
                }}
            >
                <Button type='link' data-testid='annotation-menu' className='cvat-annotation-header-menu-button cvat-annotation-header-button'>
                    <Icon component={MainMenuIcon} />{translate('Menu')}</Button>
            </Dropdown>
        </>
    );
}

export default React.memo(AnnotationMenuComponent);
