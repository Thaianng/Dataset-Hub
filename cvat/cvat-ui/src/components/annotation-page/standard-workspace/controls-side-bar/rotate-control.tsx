// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import React from 'react';
import Icon from '@ant-design/icons';
import Popover from 'antd/lib/popover';

import { RotateIcon } from 'icons';
import { Rotation } from 'reducers';
import CVATTooltip from 'components/common/cvat-tooltip';
import CVATImageOrientation from 'components/dataset-hub/components/CVATImageOrientation';
import withVisibilityHandling from './handle-popover-visibility';

export interface Props {
    clockwiseShortcut: string;
    anticlockwiseShortcut: string;
    rotateFrame(rotation: Rotation): void;
}

const CustomPopover = withVisibilityHandling(Popover, 'rotate-canvas');
function RotateControl(props: Props): JSX.Element {
    const { anticlockwiseShortcut, clockwiseShortcut, rotateFrame } = props;

    return (
        <CustomPopover
            placement='right'
            content={(
                <div className='cvat-rotate-canvas-content'>
                    <div className='cvat-rotate-canvas-view'>
                        <span className='cvat-rotate-canvas-caption'>{translate('Chỉ xoay khung nhìn của bạn')}</span>
                        <div>
                            <CVATTooltip title={formatMessage('Rotate the image anticlockwise {0}', [String(anticlockwiseShortcut)])} placement='topRight'>
                                <Icon
                                    className='cvat-rotate-canvas-controls-left'
                                    onClick={(): void => rotateFrame(Rotation.ANTICLOCKWISE90)}
                                    component={RotateIcon}
                                />
                            </CVATTooltip>
                            <CVATTooltip title={formatMessage('Rotate the image clockwise {0}', [String(clockwiseShortcut)])} placement='topRight'>
                                <Icon
                                    className='cvat-rotate-canvas-controls-right'
                                    onClick={(): void => rotateFrame(Rotation.CLOCKWISE90)}
                                    component={RotateIcon}
                                />
                            </CVATTooltip>
                        </div>
                    </div>
                    <CVATImageOrientation />
                </div>
            )}
        >
            <CVATTooltip title={translate('Rotate the image')} placement='right'>
                <Icon className='cvat-rotate-canvas-control' component={RotateIcon} />
            </CVATTooltip>
        </CustomPopover>
    );
}

Object.assign(RotateControl, { displayName: 'RotateControl' });
export default React.memo(RotateControl);
