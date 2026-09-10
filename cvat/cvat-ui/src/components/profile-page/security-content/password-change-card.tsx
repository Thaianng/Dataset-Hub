// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState, useCallback } from 'react';
import { useDispatch } from 'react-redux';

import { Col, Row } from 'antd/lib/grid';
import Card from 'antd/lib/card';
import Typography from 'antd/lib/typography';
import Button from 'antd/lib/button';

import { ChangePasswordData } from 'reducers';
import { changePasswordAsync } from 'actions/auth-actions';
import ChangePasswordForm from './change-password-form';

function PasswordChangeCard(): JSX.Element {
    const dispatch = useDispatch();
    const [showPasswordForm, setShowPasswordForm] = useState(false);

    const onShowPasswordForm = useCallback((): void => {
        setShowPasswordForm(true);
    }, []);

    const onCancelPasswordForm = useCallback((): void => {
        setShowPasswordForm(false);
    }, []);

    const onChangePassword = (data: ChangePasswordData): void => {
        dispatch(changePasswordAsync(data, onCancelPasswordForm));
    };

    return (
        <Card
            title='Mật khẩu'
            className='cvat-security-password-card'
            style={{ marginBottom: 16 }}
        >
            {showPasswordForm ? (
                <ChangePasswordForm onSubmit={onChangePassword} onCancel={onCancelPasswordForm} />
            ) : (
                <Row justify='space-between' align='middle'>
                    <Col>
                        <Typography.Text type='secondary'>
                            Đổi mật khẩu đăng nhập chung cho Dataset Hub và CVAT.
                        </Typography.Text>
                    </Col>
                    <Col>
                        <Button data-testid='profile-change-password' className='cvat-security-password-change-button' onClick={onShowPasswordForm}>
                            Đổi mật khẩu
                        </Button>
                    </Col>
                </Row>
            )}
        </Card>
    );
}

export default React.memo(PasswordChangeCard);
