// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import React, { useEffect, useState } from 'react';
import { useSelector } from 'react-redux';
import {
    Alert, Button, Slider, Spin,
} from 'antd';
import { FrameData, ObjectState } from 'cvat-core-wrapper';
import { CombinedState } from 'reducers';

export default function TableReferenceImage({ clientID }: { clientID: number }): JSX.Element {
    const frame = useSelector((state: CombinedState) => state.annotation.player.frame.data) as FrameData | null;
    const object = useSelector((state: CombinedState) => (
        state.annotation.annotations.states as ObjectState[]
    ).flatMap((entry) => [entry, ...entry.elements]).find((entry) => entry.clientID === clientID));
    const [url, setUrl] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [wholePage, setWholePage] = useState(false);
    const [zoom, setZoom] = useState(100);
    const points = object?.points.join(',');
    const rotation = object?.rotation || 0;
    useEffect(() => {
        let active = true;
        setUrl(null); setError(null);
        async function load(): Promise<void> {
            try {
                if (!frame || !points) throw new Error(translate('Không tìm thấy ảnh hoặc vùng nhãn của bảng.'));
                const positions = points.split(',').map(Number);
                const xs = positions.filter((_, index) => index % 2 === 0);
                const ys = positions.filter((_, index) => index % 2 === 1);
                let left = Math.min(...xs); let top = Math.min(...ys);
                let right = Math.max(...xs); let bottom = Math.max(...ys);
                if (rotation) {
                    const angle = (rotation * Math.PI) / 180;
                    const width = right - left; const height = bottom - top;
                    const rotatedWidth = Math.abs(width * Math.cos(angle)) + Math.abs(height * Math.sin(angle));
                    const rotatedHeight = Math.abs(width * Math.sin(angle)) + Math.abs(height * Math.cos(angle));
                    const centerX = (left + right) / 2; const centerY = (top + bottom) / 2;
                    left = centerX - (rotatedWidth / 2); right = centerX + (rotatedWidth / 2);
                    top = centerY - (rotatedHeight / 2); bottom = centerY + (rotatedHeight / 2);
                }
                left = wholePage ? 0 : Math.max(0, left - 8);
                top = wholePage ? 0 : Math.max(0, top - 8);
                right = wholePage ? frame.width : Math.min(frame.width, right + 8);
                bottom = wholePage ? frame.height : Math.min(frame.height, bottom + 8);
                if (right <= left || bottom <= top) throw new Error(translate('Vùng nhãn bảng nằm ngoài ảnh.'));
                const data = await frame.data(() => {});
                const bitmap = data.imageData instanceof Blob ? await createImageBitmap(data.imageData) :
                    data.imageData;
                try {
                    const canvas = document.createElement('canvas');
                    const scaleX = data.renderWidth / frame.width; const scaleY = data.renderHeight / frame.height;
                    canvas.width = Math.max(1, Math.ceil((right - left) * scaleX));
                    canvas.height = Math.max(1, Math.ceil((bottom - top) * scaleY));
                    const context = canvas.getContext('2d');
                    if (!context) throw new Error(translate('Trình duyệt không hỗ trợ xem ảnh bảng.'));
                    context.drawImage(bitmap, left * scaleX, top * scaleY, (right - left) * scaleX, (bottom - top) *
                         scaleY, 0, 0, canvas.width, canvas.height);
                    if (active) setUrl(canvas.toDataURL('image/png'));
                } finally { if (data.imageData instanceof Blob) bitmap.close(); }
            } catch (reason) {
                if (!(reason instanceof Error)) throw reason;
                if (active) setError(reason.message);
            }
        }
        void load();
        return () => { active = false; };
    }, [frame, points, rotation, wholePage]);
    return <section className='cvat-table-reference' aria-label={translate('Ảnh đối chiếu')}>
        <div className='cvat-table-pane-heading'><strong>{translate('Ảnh đối chiếu')}</strong>
            <Button size='small' data-testid='table-reference-whole' onClick={() => setWholePage(!wholePage)}>
                {wholePage ? translate('Vùng bảng') : translate('Toàn trang')}
            </Button>
        </div>
        <div className='cvat-table-reference-viewport'>
            {error && <Alert type='error' message={error} />}
            {!error && !url && <Spin />}
            {!error && url &&
                <img src={url} alt={wholePage ? translate('Ảnh trang chứa bảng đang gán nhãn') : translate('Vùng ảnh của bảng đang gán nhãn')}
                    data-testid='table-reference-image' style={{ width: `${zoom}%`, maxWidth: 'none' }} />}
        </div>
        <div className='cvat-table-reference-zoom'><span>{translate('Thu phóng')}</span>
            <Slider min={100} max={400} value={zoom} onChange={setZoom} aria-label={translate('Thu phóng ảnh đối chiếu')} />
            <span>{zoom}%</span>
        </div>
    </section>;
}
