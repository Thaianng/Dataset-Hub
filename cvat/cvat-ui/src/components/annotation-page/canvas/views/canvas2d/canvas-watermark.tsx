// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, {
    useEffect, useMemo, useRef, useState,
} from 'react';
import { createPortal } from 'react-dom';
import { useSelector } from 'react-redux';
import { formatMessage, translate } from 'i18n';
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
 * - a "do not share" notice with the account name, date and legal maximum fine tiled over the image, so any
 *   capture names its source;
 * - a full-page cover while a capture shortcut is held, after PrintScreen and while the window is not focused;
 * - a permanent cover when the notice is removed or altered (for example in the browser's developer tools);
 * - each attempt reported to the Hub audit log;
 * - a browser driven by software (navigator.webdriver) reported; the server then pauses viewing for partner accounts.
 * None of it takes pointer events away from the canvas.
 *
 * The amounts come from the Personal Data Protection Law, 91/2025/QH15: article 8 clause 5 caps other violations at
 * 3 billion dong for an organisation and clause 6 halves that for a person. Change the texts if the law changes.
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
    const [paused, setPaused] = useState(false);
    const pausedRef = useRef(paused);
    pausedRef.current = paused;
    const username: string = user?.username ?? '';
    const today = new Date().toLocaleDateString('vi-VN');
    const notice = translate('Tuyệt đối không chia sẻ tài liệu này');
    const fine = translate('Lộ dữ liệu cá nhân: phạt tới 1,5 tỷ đồng, có thể bị xử lý hình sự');
    const background = useMemo(
        () => watermarkBackground([notice, `${username} · ${today}`], fine),
        [notice, username, today, fine],
    );

    useEffect(() => {
        if (!user || jobId === null) return undefined;
        const report = (kind: CaptureKind): Promise<Response | undefined> => (
            fetch(`/api/dataset-hub/v1/cvat/jobs/${jobId}/capture-attempt`, {
                method: 'POST',
                credentials: 'same-origin',
                keepalive: true,
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
                body: JSON.stringify({ kind, frame: frameRef.current }),
            }).catch(() => undefined)
        );
        const setCover = (shown: boolean): void => {
            if (coverRef.current) coverRef.current.style.display = shown ? 'flex' : 'none';
        };
        const stopWatching = watchCapture(window, {
            hide: () => setCover(true),
            reveal: () => setCover(pausedRef.current),
            report: (kind) => { report(kind).catch(() => undefined); },
        }, notice);

        if (navigator.webdriver) {
            report('automation').then(async (response) => {
                if (response?.ok && (await response.json()).paused) setPaused(true);
            }).catch(() => undefined);
        }

        const mark = markRef.current;
        const baseline = watermarkState(mark);
        let reported = false;
        const check = (): void => {
            if (reported || watermarkState(markRef.current) === baseline) return;
            reported = true;
            setTampered(true);
            report('tamper').catch(() => undefined);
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
    let explanation = translate('Nội dung tạm ẩn. Quay lại cửa sổ này để tiếp tục.');
    if (paused) {
        explanation = translate('Trình duyệt này đang do phần mềm điều khiển nên không xem được ảnh. Hãy dùng trình duyệt thông thường.');
    } else if (tampered) {
        explanation = translate('Lớp bảo vệ của trang đã bị thay đổi. Tải lại trang để tiếp tục làm việc.');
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
                    style={{ display: tampered || paused ? 'flex' : 'none' }}
                >
                    <strong>{notice}</strong>
                    <span>{explanation}</span>
                    <ul data-testid='capture-cover-terms'>
                        <li>{translate('Hợp đồng cấm gửi ảnh cho bên thứ ba, kể cả đưa vào công cụ AI.')}</li>
                        <li>{translate('Luật Bảo vệ dữ liệu cá nhân (91/2025/QH15), Điều 7 nghiêm cấm chiếm đoạt, cố ý làm lộ, làm mất dữ liệu cá nhân.')}</li>
                        <li>{translate('Điều 8: cá nhân vi phạm bị phạt tới 1,5 tỷ đồng, tổ chức tới 3 tỷ đồng, có thể bị truy cứu trách nhiệm hình sự và phải bồi thường nếu gây thiệt hại.')}</li>
                        <li>{formatMessage('Lần chụp màn hình bị phát hiện sẽ được lưu kèm tên tài khoản {0}.', [username])}</li>
                    </ul>
                </div>,
                document.body,
            )}
        </>
    );
}
