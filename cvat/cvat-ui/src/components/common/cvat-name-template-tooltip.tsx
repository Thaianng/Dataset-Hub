// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import React from 'react';

interface NameTemplateTooltipProps {
    example: string;
}

function NameTemplateTooltip({ example }: NameTemplateTooltipProps): React.JSX.Element {
    return (
        <>{translate('You can use the template:')}<ul style={{ marginBottom: 0 }}>
            <li>
                <code>{'{{id}}'}</code>
                <br />{translate('- resource id')}</li>
            <li>
                <code>{'{{name}}'}</code>
                <br />{translate('- resource name')}</li>
            <li>
                <code>{'{{index}}'}</code>
                <br />{translate('- index in selection')}</li>
        </ul>
        <div>{translate('Example:')}<br />
            <i>{example}</i>
        </div>
        </>
    );
}

export default React.memo(NameTemplateTooltip);
