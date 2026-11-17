// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import { JobsQuery } from 'reducers';
import { CSVColumn } from 'utils/csv-writer';
import { getCore, Job } from 'cvat-core-wrapper';
import createCSVExportButton from '../export-csv-button-hoc';

const cvat = getCore();

const columns: CSVColumn<Job>[] = [
    { header: 'ID', accessor: (job) => job.id },
    { header: translate('Job URL'), accessor: (job) => `${window.location.origin}/tasks/${job.taskId}/jobs/${job.id}` },
    { header: translate('Task ID'), accessor: (job) => job.taskId },
    { header: translate('Task Name'), accessor: (job) => job.taskName ?? '' },
    { header: translate('Task URL'), accessor: (job) => `${window.location.origin}/tasks/${job.taskId}` },
    { header: translate('Project ID'), accessor: (job) => job.projectId },
    { header: translate('Project Name'), accessor: (job) => job.projectName ?? '' },
    { header: translate('Project URL'), accessor: (job) => (job.projectId ? `${window.location.origin}/projects/${job.projectId}` : '') },
    { header: translate('Assignee'), accessor: (job) => job.assignee?.username ?? '' },
    { header: translate('Stage'), accessor: (job) => job.stage },
    { header: translate('State'), accessor: (job) => job.state },
    { header: translate('Type'), accessor: (job) => job.type },
    { header: translate('Start Frame'), accessor: (job) => job.startFrame },
    { header: translate('Stop Frame'), accessor: (job) => job.stopFrame },
    { header: translate('Frame Count'), accessor: (job) => job.stopFrame - job.startFrame + 1 },
    {
        header: translate('Created Date'),
        accessor: (job) => job.createdDate,
    },
    {
        header: translate('Updated Date'),
        accessor: (job) => job.updatedDate,
    },
];

const JobsCSVExportButton = createCSVExportButton<Job, JobsQuery>({
    resourceName: 'jobs',
    className: 'cvat-jobs-export-csv-button',
    tooltipTitle: translate('Export jobs to CSV'),
    columns,
    uniqueKey: 'id',
    fetchPage: async (query) => {
        const jobs = await cvat.jobs.get(query);
        return {
            results: jobs,
            count: jobs.count,
        };
    },
});

export default JobsCSVExportButton;
