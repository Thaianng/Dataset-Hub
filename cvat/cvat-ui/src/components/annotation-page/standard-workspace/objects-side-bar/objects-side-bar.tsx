// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import './styles.scss';
import React, {
    TransitionEvent, useEffect, useState,
} from 'react';
import { connect } from 'react-redux';
import { useLocation } from 'react-router';
import {
    AppstoreOutlined, BorderOutlined, FontSizeOutlined, FormOutlined, MenuFoldOutlined,
    MenuUnfoldOutlined, MessageOutlined, PartitionOutlined, TagsOutlined,
} from '@ant-design/icons';
import Tabs from 'antd/lib/tabs';
import Layout from 'antd/lib/layout';
import Select from 'antd/lib/select';
import Tooltip from 'antd/lib/tooltip';
import message from 'antd/lib/message';

import {
    ActiveControl, CombinedState, Workspace,
} from 'reducers';
import {
    DimensionType, Job, Label, ObjectState,
} from 'cvat-core-wrapper';
import { ThunkDispatch } from 'utils/redux';
import {
    AnnotationTask, annotationTaskNames, availableAnnotationTasks, taskLabels,
} from 'utils/annotation-task';
import LabelsList from 'components/annotation-page/standard-workspace/objects-side-bar/labels-list';
import { collapseSidebar as collapseSidebarAction, changeAnnotationTask } from 'actions/annotation-actions';
import DocumentLabelEditor from 'components/annotation-page/document-label-editor/document-label-editor';
import CVATDocumentKie from 'components/dataset-hub/components/CVATDocumentKie';
import AppearanceBlock from 'components/annotation-page/appearance-block';
import IssuesListComponent from 'components/annotation-page/standard-workspace/objects-side-bar/issues-list';
import JobQuestions from 'components/dataset-hub/components/JobQuestions';
import useJobQuestions from 'components/dataset-hub/components/useJobQuestions';
import { OBJECTS_SIDEBAR_OPEN_Z_LAYER_EVENT } from 'utils/objects-sidebar';

interface OwnProps {
    objectsList: JSX.Element;
}

interface StateToProps {
    sidebarCollapsed: boolean;
    jobInstance: Job | null | undefined;
    taskContext: AnnotationTask;
    labels: Label[];
    taskCategories: string[];
    states: ObjectState[];
    annotator: boolean;
    taskSwitchBlocked: boolean;
    workspace: Workspace;
}

interface DispatchToProps {
    collapseSidebar(): void;
    changeTask(task: AnnotationTask): void;
}

function mapStateToProps(state: CombinedState): StateToProps {
    const {
        annotation: {
            sidebarCollapsed,
            job: { instance: jobInstance },
        },
    } = state;

    return {
        sidebarCollapsed,
        jobInstance,
        taskContext: state.annotation.taskContext,
        labels: state.annotation.job.labels,
        taskCategories: state.annotation.job.taskCategories,
        states: state.annotation.annotations.states,
        annotator: state.auth.user?.accountType === 'annotator',
        workspace: state.annotation.workspace,
        taskSwitchBlocked: state.annotation.canvas.activeControl !== ActiveControl.CURSOR ||
            !!state.annotation.editing.objectState || !!state.annotation.simplify.objectState ||
            state.annotation.player.navigationBlocked || state.annotation.annotations.saving.uploading ||
            !!state.annotation.historyPreview?.loading,
    };
}

function mapDispatchToProps(dispatch: ThunkDispatch): DispatchToProps {
    return {
        changeTask(task: AnnotationTask): void {
            dispatch(changeAnnotationTask(task));
        },
        collapseSidebar(): void {
            dispatch(collapseSidebarAction());
        },
    };
}

const taskIcons: Record<AnnotationTask, JSX.Element> = {
    all: <AppstoreOutlined />,
    kie: <FormOutlined />,
    detection: <BorderOutlined />,
    ocr: <FontSizeOutlined />,
    qa: <MessageOutlined />,
    segmentation: <PartitionOutlined />,
    classification: <TagsOutlined />,
};

function ObjectsSideBar(props: StateToProps & DispatchToProps & OwnProps): JSX.Element {
    const {
        sidebarCollapsed, collapseSidebar, objectsList, jobInstance, taskContext, labels,
        taskSwitchBlocked, changeTask, workspace, states, taskCategories, annotator,
    } = props;
    const [activeTab, setActiveTab] = useState('objects');
    const search = new URLSearchParams(useLocation().search);
    const linkedIssue = search.get('issue');
    const linkedQuestions = search.get('panel') === 'questions';
    const { data: questions } = useJobQuestions();
    useEffect(() => {
        if (linkedQuestions) setActiveTab('questions');
        else setActiveTab(linkedIssue ? 'issues' : 'objects');
    }, [jobInstance?.id, workspace, linkedIssue, linkedQuestions]);
    useEffect((): () => void => {
        const onOpenZLayer = (): void => {
            setActiveTab('objects');
        };

        window.addEventListener(OBJECTS_SIDEBAR_OPEN_Z_LAYER_EVENT, onOpenZLayer);

        return (): void => {
            window.removeEventListener(OBJECTS_SIDEBAR_OPEN_Z_LAYER_EVENT, onOpenZLayer);
        };
    }, []);

    const collapse = (): void => {
        const [collapser] = window.document.getElementsByClassName('cvat-objects-sidebar');
        const listener = (event: TransitionEvent): void => {
            if (event.target && event.propertyName === 'width' && event.target === collapser) {
                window.dispatchEvent(new Event('resize'));
                (collapser as HTMLElement).removeEventListener('transitionend', listener as any);
            }
        };

        if (collapser) {
            (collapser as HTMLElement).addEventListener('transitionend', listener as any);
        }

        collapseSidebar();
    };

    const is2D = jobInstance ? jobInstance.dimension === DimensionType.DIMENSION_2D : true;
    const tasks = availableAnnotationTasks(labels, states, taskCategories);
    const showTaskSelector = is2D && [Workspace.STANDARD, Workspace.REVIEW].includes(workspace);
    const needsLabels = taskContext !== 'all' && taskContext !== 'qa' && !taskLabels(labels, taskContext).length;
    const projectLabels = ['detection', 'segmentation', 'classification'].includes(taskContext);
    const selectTask = (task: AnnotationTask): void => {
        try {
            changeTask(task);
            setActiveTab(task === 'qa' ? 'document' : 'objects');
        } catch (error) {
            message.warning(String(error));
        }
    };
    const selectTab = (tab: string): void => {
        if (tab === 'document' && tasks.includes('qa')) selectTask('qa');
        else if (taskContext === 'qa') selectTask('all');
        setActiveTab(tab);
    };
    return (
        <Layout.Sider
            className='cvat-objects-sidebar'
            theme='light'
            width={320}
            collapsedWidth={0}
            reverseArrow
            collapsible
            trigger={null}
            collapsed={sidebarCollapsed}
        >
            {/* eslint-disable-next-line */}
            <span
                className='cvat-objects-sidebar-sider'
                onClick={collapse}
            >
                {sidebarCollapsed ? <MenuFoldOutlined title={translate('Show')} /> : <MenuUnfoldOutlined title={translate('Hide')} />}
            </span>

            {showTaskSelector && !sidebarCollapsed && <div className='cvat-annotation-task-selector'>
                <span id='cvat-annotation-task-label'>{translate('Tác vụ')}</span>
                <Tooltip title={taskSwitchBlocked ? translate('Hoàn tất thao tác hoặc nhấn Esc trước khi đổi tác vụ.') : null}>
                    <Select<AnnotationTask>
                        id='cvat-annotation-task'
                        data-testid='annotation-task-selector'
                        aria-labelledby='cvat-annotation-task-label'
                        popupClassName='cvat-annotation-task-options'
                        value={taskContext}
                        disabled={taskSwitchBlocked}
                        onChange={selectTask}
                        options={tasks.map((task) => ({
                            value: task,
                            label: <span className='cvat-annotation-task-option' data-testid={`annotation-task-option-${task}`}>
                                {taskIcons[task]}<span>{annotationTaskNames[task]}</span>
                            </span>,
                        }))}
                    />
                </Tooltip>
            </div>}
            {showTaskSelector && !sidebarCollapsed && needsLabels && <div
                className='cvat-annotation-task-empty' data-testid='annotation-task-empty' role='status'
            >
                <strong>{`${translate('Chưa có lớp nhãn')} `}{annotationTaskNames[taskContext]}</strong>
                <p>{projectLabels ? translate('Quản lý cần thêm lớp nhãn trong Project CVAT, rồi mở lại job để gán nhãn.') :
                    formatMessage('Tải nhãn {0} vào Hub, rồi mở lại job để gán nhãn.', [String(annotationTaskNames[taskContext])])}</p>
                {projectLabels && !annotator && jobInstance?.projectId && <a href={`/projects/${jobInstance.projectId}`}
                    target='_blank' rel='noopener noreferrer' data-testid='annotation-task-configure'>{translate('Mở cấu hình nhãn')}</a>}
            </div>}
            <Tabs
                type='card'
                activeKey={activeTab}
                onChange={selectTab}
                className='cvat-objects-sidebar-tabs'
                items={[{
                    key: 'objects',
                    label: translate('Objects'),
                    children: <><CVATDocumentKie />{objectsList}</>,
                }, {
                    key: 'labels',
                    label: translate('Labels'),
                    forceRender: true,
                    children: <LabelsList />,
                }, ...(is2D ? [{
                    key: 'document',
                    disabled: taskSwitchBlocked,
                    label: <span data-testid='document-label-tab'>{translate('QA')}</span>,
                    children: <DocumentLabelEditor key={jobInstance?.id} />,
                }, {
                    key: 'issues',
                    label: <span data-testid='annotation-issues-tab'>{translate('Issues')}</span>,
                    children: <IssuesListComponent />,
                }] : []), ...(is2D && questions ? [{
                    key: 'questions',
                    label: <span data-testid='annotation-questions-tab'>
                        {translate(questions.can_answer ? 'Câu hỏi' : 'Hỏi admin')}
                    </span>,
                    children: <JobQuestions key={jobInstance?.id} />,
                }] : [])]}
            />
            {!sidebarCollapsed && activeTab !== 'document' && <AppearanceBlock />}
        </Layout.Sider>
    );
}

export default connect(mapStateToProps, mapDispatchToProps)(React.memo(ObjectsSideBar));
