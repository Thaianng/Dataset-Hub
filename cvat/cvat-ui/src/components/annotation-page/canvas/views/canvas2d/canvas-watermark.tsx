// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useMemo } from 'react';
import { useSelector } from 'react-redux';
import { translate } from 'i18n';
import { CombinedState } from 'reducers';
import { watermarkBackground } from './watermark';

/**
 * "Do not share" notice tiled over the image of every job, for every account. It names the signed-in account
 * so a photo or screenshot of the screen can be traced. It never takes pointer events.
 */
export default function CanvasWatermark(): JSX.Element | null {
    const user = useSelector((state: CombinedState) => state.auth.user);
    const username: string = user?.username ?? '';
    const background = useMemo(
        () => watermarkBackground([translate('Tuyệt đối không chia sẻ tài liệu này'), username]),
        [username],
    );
    if (!user) {
        return null;
    }
    return <div className='cvat-canvas-watermark' data-testid='canvas-watermark' aria-hidden='true' style={background} />;
}
