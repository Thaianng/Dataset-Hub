// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import React, { useEffect, useState } from 'react';
import { useSelector } from 'react-redux';
import Button from 'antd/lib/button';
import { BookOutlined } from '@ant-design/icons';
import { CombinedState } from 'reducers';

/**
 * Opens the Hub example library of this job's dataset in a side tab, on the label the annotator is working
 * with: the selected object's label, else the label chosen for drawing. Hidden when there is no library.
 */
export default function ExampleLibraryButton(): JSX.Element | null {
    const jobId = useSelector((state: CombinedState) => state.annotation.job.instance?.id);
    const labels = useSelector((state: CombinedState) => state.annotation.job.labels);
    const activeLabelID = useSelector((state: CombinedState) => state.annotation.drawing.activeLabelID);
    const activated = useSelector((state: CombinedState) => {
        const { activatedStateID, states } = state.annotation.annotations;
        return activatedStateID === null ? null :
            states.find((entry) => entry.clientID === activatedStateID)?.label?.name ?? null;
    });
    const [datasetId, setDatasetId] = useState<string | null>(null);

    useEffect(() => {
        setDatasetId(null);
        if (!jobId) return undefined;
        const controller = new AbortController();
        fetch(`/api/dataset-hub/v1/cvat/jobs/${jobId}/example-library`, {
            credentials: 'same-origin', signal: controller.signal,
        }).then((response) => (response.ok ? response.json() : null))
            .then((body: { dataset_id: string } | null) => setDatasetId(body?.dataset_id ?? null))
            .catch(() => setDatasetId(null));
        return () => controller.abort();
    }, [jobId]);

    if (!datasetId) return null;
    const label = activated ?? labels.find((entry) => entry.id === activeLabelID)?.name ?? null;
    const url = `/examples/${datasetId}${label ? `?label=${encodeURIComponent(label)}` : ''}`;
    return (
        <Button
            type='link'
            className='cvat-annotation-header-example-library-button cvat-annotation-header-button'
            data-testid='annotation-example-library'
            title={label ? `${translate('Thư viện mẫu')}: ${label}` : translate('Thư viện mẫu')}
            onClick={() => window.open(url, 'dataset-hub-example-library')}
        >
            <BookOutlined />
            {translate('Mẫu')}
        </Button>
    );
}
