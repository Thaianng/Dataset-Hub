// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import React from 'react';
import { RouteComponentProps, useHistory } from 'react-router';
import { withRouter } from 'react-router-dom';
import { Row, Col } from 'antd/lib/grid';
import Radio from 'antd/lib/radio';
import Typography from 'antd/lib/typography';
import Button from 'antd/lib/button';

import SigningLayout, { formSizes } from 'components/signing-common/signing-layout';
import LoginForm, { LoginData } from './login-form';

interface LoginPageComponentProps {
    fetching: boolean;
    renderResetPassword: boolean;
    renderRegistrationComponent: boolean;
    renderBasicLoginComponent: boolean;
    renderKeycloakLoginComponent: boolean;
    hasEmailVerificationBeenSent: boolean;
    onLogin: (credential: string, password: string) => void;
}

function LoginPageComponent(props: LoginPageComponentProps & RouteComponentProps): JSX.Element {
    const history = useHistory();
    const target = new URLSearchParams(props.location.search).get('next');
    const workspace = target && /^\/(jobs|tasks|projects)(\/|$)/.test(target) ? 'cvat' : 'hub';
    const {
        fetching, renderResetPassword, renderRegistrationComponent, renderBasicLoginComponent,
        hasEmailVerificationBeenSent, renderKeycloakLoginComponent, onLogin,
    } = props;

    if (hasEmailVerificationBeenSent) {
        history.push('/auth/email-verification-sent');
    }
    return (
        <SigningLayout>
            <Col {...formSizes.wrapper}>
                <Row justify='center'>
                    <Col {...formSizes.form}>
                        <div className='hub-login-panel' data-testid='login-panel'>
                            <Radio.Group value={workspace} buttonStyle='solid' size='large'
                                aria-label={translate('Không gian đăng nhập')} data-testid='login-workspace-switch'
                                className='hub-login-workspace'
                                onChange={(event) => history.replace({
                                    pathname: '/auth/login',
                                    search: new URLSearchParams({
                                        next: event.target.value === 'cvat' ? '/jobs' :
                                            '/datasets',
                                    }).toString(),
                                })}>
                                <Radio.Button value='hub' data-testid='login-hub'>Dataset Hub</Radio.Button>
                                <Radio.Button value='cvat' data-testid='login-cvat'>{translate('CVAT · Gán nhãn')}</Radio.Button>
                            </Radio.Group>
                            <Typography.Paragraph type='secondary'>
                                {workspace === 'cvat' ? translate('Đăng nhập để mở các job được giao.') :
                                    translate('Quản lý dữ liệu, phiên bản và đội ngũ gán nhãn.')}
                            </Typography.Paragraph>
                            {renderKeycloakLoginComponent && <Button
                                block
                                size='large'
                                data-testid='login-keycloak'
                                className='hub-keycloak-login'
                                onClick={() => {
                                    const next = workspace === 'cvat' ? '/jobs' : '/datasets';
                                    window.location.assign(
                                        `/api/auth/oidc/keycloak/login/?process=login&next=${encodeURIComponent(
                                            next)}`);
                                }}
                            >{translate('Đăng nhập bằng Viettel SSO')}</Button>}
                            <LoginForm
                                fetching={fetching}
                                renderResetPassword={renderResetPassword}
                                renderRegistrationComponent={renderRegistrationComponent}
                                renderBasicLoginComponent={renderBasicLoginComponent}
                                onSubmit={(loginData: LoginData): void => {
                                    onLogin(loginData.credential, loginData.password);
                                }}
                            />
                        </div>
                    </Col>
                </Row>
            </Col>
        </SigningLayout>
    );
}

export default withRouter(LoginPageComponent);
