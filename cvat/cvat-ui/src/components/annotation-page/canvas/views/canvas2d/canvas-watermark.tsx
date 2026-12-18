// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    useEffect, useMemo, useRef, useState,
} from 'react';
import { createPortal } from 'react-dom';
import { useSelector } from 'react-redux';
import { translate } from 'i18n';
import { CombinedState } from 'reducers';
import {
    CaptureKind, watchCapture, watermarkBackground, watermarkState,
} from './watermark';

function csrfToken(): string {
    const cookie = document.cookie.split('; ').find((value) => value.startsWith('csrftoken='));
    return cookie ? decodeURIComponent(cookie.substring('csrftoken='.length)) : '';
}

/**
 * Protection for the job canvas, for every account:
 * - a "do not share" notice with the account name and date tiled over the image, so any capture names its source;
 * - a full-page cover while a capture shortcut is held, after PrintScreen and while the window is not focused;
 * - a permanent cover when the notice is removed or altered (for example in the browser's developer tools);
 * - each attempt reported to the Hub audit log.
 * None of it takes pointer events away from the canvas.
 */
export default function CanvasWatermark(): JSX.Element | null {
    const user = useSelector((state: CombinedState) => state.auth.user);
    const jobId = useSelector((state: CombinedState) => state.annotation.job.instance?.id ?? null);
    const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
    const frameRef = useRef(frame);
    frameRef.current = frame;
    const markRef = useRef<HTMLDivElement>(null);
    const coverRef = useRef<HTMLDivElement>(null);
    const [tampered, setTampered] = useState(false);
    const username: string = user?.username ?? '';
    const today = new Date().toLocaleDateString('vi-VN');
    const notice = translate('Tuyệt đối không chia sẻ tài liệu này');
    const background = useMemo(
        () => watermarkBackground([notice, `${username} · ${today}`]),
        [notice, username, today],
    );

    useEffect(() => {
        if (!user || jobId === null) return undefined;
        const report = (kind: CaptureKind): void => {
            fetch(`/api/dataset-hub/v1/cvat/jobs/${jobId}/capture-attempt`, {
                method: 'POST',
                credentials: 'same-origin',
                keepalive: true,
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
                body: JSON.stringify({ kind, frame: frameRef.current }),
            }).catch(() => undefined);
        };
        const setCover = (shown: boolean): void => {
            if (coverRef.current) coverRef.current.style.display = shown ? 'flex' : 'none';
        };
        const stopWatching = watchCapture(window, {
            hide: () => setCover(true),
            reveal: () => setCover(false),
            report,
        }, notice);

        const mark = markRef.current;
        const baseline = watermarkState(mark);
        let reported = false;
        const check = (): void => {
            if (reported || watermarkState(markRef.current) === baseline) return;
            reported = true;
            setTampered(true);
            report('tamper');
        };
        const observer = new MutationObserver(check);
        if (mark?.parentElement) {
            observer.observe(mark.parentElement, { childList: true });
            observer.observe(mark, { attributes: true });
        }
        const interval = window.setInterval(check, 1500);
        return () => {
            stopWatching();
            observer.disconnect();
            window.clearInterval(interval);
        };
    }, [user, jobId, background, notice]);

    if (!user) {
        return null;
    }
    return (
        <>
            <div ref={markRef} className='cvat-canvas-watermark' data-testid='canvas-watermark' aria-hidden='true' style={background} />
            {createPortal(
                <div
                    ref={coverRef}
                    className='cvat-capture-cover'
                    data-testid='capture-cover'
                    role='alert'
                    style={{ display: tampered ? 'flex' : 'none' }}
                >
                    <strong>{notice}</strong>
                    <span>
                        {tampered ?
                            translate('Lớp bảo vệ của trang đã bị thay đổi. Tải lại trang để tiếp tục làm việc.') :
                            translate('Nội dung tạm ẩn. Quay lại cửa sổ này để tiếp tục.')}
                    </span>
                </div>,
                document.body,
            )}
        </>
    );
}
