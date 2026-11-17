// Copyright (C) 2020-2022 Intel Corporation
//
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import React from 'react';

import Form from 'antd/lib/form';
import { LockOutlined } from '@ant-design/icons';
import Button from 'antd/lib/button';
import Input from 'antd/lib/input';
import { Row } from 'antd/lib/grid';

import { ChangePasswordData } from 'reducers';
import { validateConfirmation, validatePassword } from 'components/register-page/register-form';

interface Props {
    onSubmit(loginData: ChangePasswordData): void;
    onCancel(): void;
}

function ChangePasswordFormComponent({ onSubmit, onCancel }: Props): JSX.Element {
    return (
        <Form onFinish={onSubmit} layout='vertical' className='cvat-change-password-form'>
            <Form.Item
                hasFeedback
                name='oldPassword'
                label={translate('Mật khẩu hiện tại')}
                rules={[
                    {
                        required: true,
                        message: translate('Nhập mật khẩu hiện tại.'),
                    },
                ]}
            >
                <Input.Password
                    autoComplete='current-password'
                    data-testid='profile-old-password'
                    prefix={<LockOutlined style={{ color: 'rgba(0, 0, 0, 0.25)' }} />}
                    placeholder={translate('Mật khẩu hiện tại')}
                />
            </Form.Item>

            <Form.Item
                hasFeedback
                name='newPassword1'
                label={translate('Mật khẩu mới')}
                rules={[
                    {
                        required: true,
                        message: translate('Nhập mật khẩu mới.'),
                    },
                    validatePassword,
                ]}
            >
                <Input.Password
                    autoComplete='new-password'
                    data-testid='profile-new-password'
                    prefix={<LockOutlined style={{ color: 'rgba(0, 0, 0, 0.25)' }} />}
                    placeholder={translate('Mật khẩu mới')}
                />
            </Form.Item>

            <Form.Item
                hasFeedback
                name='newPassword2'
                label={translate('Nhập lại mật khẩu mới')}
                dependencies={['newPassword1']}
                rules={[
                    {
                        required: true,
                        message: translate('Nhập lại mật khẩu mới.'),
                    },
                    validateConfirmation('newPassword1'),
                ]}
            >
                <Input.Password
                    autoComplete='new-password'
                    data-testid='profile-confirm-password'
                    prefix={<LockOutlined style={{ color: 'rgba(0, 0, 0, 0.25)' }} />}
                    placeholder={translate('Nhập lại mật khẩu mới')}
                />
            </Form.Item>

            <Form.Item>
                <Row justify='end'>
                    <Button
                        className='cvat-change-password-cancel-button'
                        onClick={onCancel}
                        data-testid='profile-password-cancel'
                    >{translate('Huỷ')}</Button>
                    <Button
                        type='primary'
                        htmlType='submit'
                        data-testid='profile-password-submit'
                        className='cvat-change-password-form-button'
                    >{translate('Lưu mật khẩu')}</Button>
                </Row>
            </Form.Item>
        </Form>
    );
}

export default React.memo(ChangePasswordFormComponent);
