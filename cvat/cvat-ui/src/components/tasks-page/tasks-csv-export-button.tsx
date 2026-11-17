// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import { TasksQuery } from 'reducers';
import { CSVColumn } from 'utils/csv-writer';
import { getCore, Task } from 'cvat-core-wrapper';
import createCSVExportButton from '../export-csv-button-hoc';

const cvat = getCore();

const columns: CSVColumn<Task>[] = [
    { header: 'ID', accessor: (task) => task.id },
    { header: translate('Name'), accessor: (task) => task.name },
    { header: translate('Task URL'), accessor: (task) => `${window.location.origin}/tasks/${task.id}` },
    { header: translate('Project ID'), accessor: (task) => task.projectId },
    { header: translate('Project Name'), accessor: (task) => task.projectName ?? '' },
    { header: translate('Project URL'), accessor: (task) => (task.projectId ? `${window.location.origin}/projects/${task.projectId}` : '') },
    { header: translate('Owner'), accessor: (task) => task.owner?.username ?? '' },
    { header: translate('Assignee'), accessor: (task) => task.assignee?.username ?? '' },
    { header: translate('Status'), accessor: (task) => task.status },
    { header: translate('Mode'), accessor: (task) => task.mode },
    { header: translate('Size'), accessor: (task) => task.size },
    { header: translate('Subset'), accessor: (task) => task.subset ?? '' },
    {
        header: translate('Created Date'),
        accessor: (task) => task.createdDate,
    },
    {
        header: translate('Updated Date'),
        accessor: (task) => task.updatedDate,
    },
    { header: translate('Bug Tracker'), accessor: (task) => task.bugTracker ?? '' },
];

const TasksCSVExportButton = createCSVExportButton<Task, TasksQuery>({
    resourceName: 'tasks',
    className: 'cvat-tasks-export-csv-button',
    tooltipTitle: translate('Export tasks to CSV'),
    columns,
    uniqueKey: 'id',
    fetchPage: async (query) => {
        const tasks = await cvat.tasks.get(query);
        return {
            results: tasks,
            count: tasks.count,
        };
    },
});

export default TasksCSVExportButton;
