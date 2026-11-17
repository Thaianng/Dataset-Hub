// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import { ProjectsQuery } from 'reducers';
import { CSVColumn } from 'utils/csv-writer';
import { getCore, Project } from 'cvat-core-wrapper';
import createCSVExportButton from '../export-csv-button-hoc';

const cvat = getCore();

const columns: CSVColumn<Project>[] = [
    { header: 'ID', accessor: (project) => project.id },
    { header: translate('Name'), accessor: (project) => project.name },
    { header: translate('Project URL'), accessor: (project) => `${window.location.origin}/projects/${project.id}` },
    { header: translate('Owner'), accessor: (project) => project.owner?.username ?? '' },
    { header: translate('Assignee'), accessor: (project) => project.assignee?.username ?? '' },
    { header: translate('Status'), accessor: (project) => project.status },
    { header: translate('Dimension'), accessor: (project) => project.dimension },
    {
        header: translate('Task Subsets'),
        accessor: (project) => (
            project.subsets && project.subsets.length > 0 ?
                project.subsets.join(', ') :
                ''
        ),
    },
    {
        header: translate('Created Date'),
        accessor: (project) => project.createdDate,
    },
    {
        header: translate('Updated Date'),
        accessor: (project) => project.updatedDate,
    },
    { header: translate('Bug Tracker'), accessor: (project) => project.bugTracker ?? '' },
];

const ProjectsCSVExportButton = createCSVExportButton<Project, ProjectsQuery>({
    resourceName: 'projects',
    className: 'cvat-projects-export-csv-button',
    tooltipTitle: translate('Export projects to CSV'),
    columns,
    uniqueKey: 'id',
    fetchPage: async (query) => {
        const projects = await cvat.projects.get(query);
        return {
            results: projects,
            count: projects.count,
        };
    },
});

export default ProjectsCSVExportButton;
