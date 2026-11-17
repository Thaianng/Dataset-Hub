// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import Spin from 'antd/lib/spin';
import Alert from 'antd/lib/alert';
import React, { useEffect, useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { useLocation } from 'react-router';

import { saveLogsAsync } from 'actions/annotation-actions';
import { logoutAsync } from 'actions/auth-actions';
import { CombinedState } from 'reducers';

interface EndSessionResponse {
    url: string;
}

async function requestEndSessionURL(mode: 'logout' | 'switch', nextPath: string): Promise<string> {
    const query = new URLSearchParams({ mode, next: nextPath });
    const response = await fetch(`/api/auth/oidc/keycloak/end-session/?${query.toString()}`, {
        credentials: 'same-origin',
    });
    const body: unknown = await response.json();
    if (!response.ok) {
        const detail = typeof body === 'object' && body !== null && 'detail' in body &&
            typeof body.detail === 'string' ? body.detail : `HTTP ${response.status}`;
        throw new Error(formatMessage('Không thể chuẩn bị đăng xuất SSO: {0}', [String(detail)]));
    }
    if (typeof body !== 'object' || body === null || !('url' in body) || typeof body.url !== 'string') {
        throw new Error(translate('Máy chủ trả về địa chỉ đăng xuất SSO không hợp lệ'));
    }
    return (body as EndSessionResponse).url;
}

function LogoutComponent(): JSX.Element {
    const dispatch = useDispatch();
    const location = useLocation();
    const keycloakEnabled = useSelector((state: CombinedState) => state.serverAPI.configuration.isKeycloakEnabled);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        const query = new URLSearchParams(location.search);
        const mode = query.get('mode') === 'switch' ? 'switch' : 'logout';
        const nextPath = query.get('next') || '/datasets';

        async function logout(): Promise<void> {
            try {
                await dispatch(saveLogsAsync());
                const endSessionURL = keycloakEnabled ? await requestEndSessionURL(mode, nextPath) :
                    `/auth/login${mode === 'switch' ? `?next=${encodeURIComponent(nextPath)}` : ''}`;
                await dispatch(logoutAsync());
                window.location.assign(endSessionURL);
            } catch (logoutError) {
                setError(logoutError instanceof Error ? logoutError.message : String(logoutError));
            }
        }

        logout();
    }, []);

    if (error) {
        return (
            <div className='cvat-logout-page cvat-spinner-container'>
                <Alert type='error' showIcon message={translate('Không thể đăng xuất')} description={error} />
            </div>
        );
    }

    return (
        <div className='cvat-logout-page cvat-spinner-container'>
            <Spin className='cvat-spinner' />
        </div>
    );
}

export default React.memo(LogoutComponent);
