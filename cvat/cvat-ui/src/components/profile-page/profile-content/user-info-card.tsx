// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import React, { useEffect } from 'react';
import { useSelector, useDispatch } from 'react-redux';
import { isEqual } from 'lodash';
import { CombinedState } from 'reducers';

import Form from 'antd/lib/form';
import Card from 'antd/lib/card';
import { Col, Row } from 'antd/lib/grid';
import Input from 'antd/lib/input';
import Button from 'antd/lib/button';

import { updateUserAsync } from 'actions/auth-actions';
import validationRules from 'utils/validation-rules';

interface ProfileFormValues {
    username?: string;
    email?: string;
    firstName?: string;
    lastName?: string;
}

function UserInfoCard(): JSX.Element {
    const user = useSelector((state: CombinedState) => state.auth.user);
    const dispatch = useDispatch();
    const [form] = Form.useForm();

    const initialValues: ProfileFormValues = {
        username: user?.username,
        email: user?.email,
        firstName: user?.firstName,
        lastName: user?.lastName,
    };

    useEffect(() => {
        form.setFieldsValue(initialValues);
    }, [user, form]);

    const onFinish = async (values: ProfileFormValues): Promise<void> => {
        const currentEditableValues = {
            username: values.username,
            firstName: values.firstName,
            lastName: values.lastName,
        };
        const initialEditableValues = {
            username: initialValues.username,
            firstName: initialValues.firstName,
            lastName: initialValues.lastName,
        };
        if (user && !isEqual(currentEditableValues, initialEditableValues)) {
            const updatedFields: Parameters<typeof user.save>[0] = {};
            if (values.username !== initialValues.username) {
                updatedFields.username = values.username;
            }
            if (values.firstName !== initialValues.firstName) {
                updatedFields.firstName = values.firstName;
            }
            if (values.lastName !== initialValues.lastName) {
                updatedFields.lastName = values.lastName;
            }

            await dispatch(updateUserAsync(user, updatedFields));
        }
    };

    return (
        <Card title={translate('Thông tin cá nhân')} className='cvat-profile-info-card'>
            <Form
                form={form}
                layout='vertical'
                onFinish={onFinish}
                initialValues={initialValues}
            >
                <Row gutter={16}>
                    <Col xs={24} sm={12}>
                        <Form.Item
                            label={translate('Tên')}
                            name='firstName'
                            rules={validationRules.firstName.map((rule) => ({ ...rule, required: false }))}
                        >
                            <Input data-testid='profile-first-name' autoComplete='given-name' />
                        </Form.Item>
                    </Col>
                    <Col xs={24} sm={12}>
                        <Form.Item
                            label={translate('Họ')}
                            name='lastName'
                            rules={validationRules.lastName.map((rule) => ({ ...rule, required: false }))}
                        >
                            <Input data-testid='profile-last-name' autoComplete='family-name' />
                        </Form.Item>
                    </Col>
                </Row>
                <Form.Item
                    label={translate('Email')}
                    name='email'
                >
                    <Input disabled />
                </Form.Item>
                <Form.Item
                    label={translate('Tên đăng nhập')}
                    name='username'
                    rules={validationRules.userName}
                >
                    <Input data-testid='profile-username' autoComplete='username' />
                </Form.Item>

                <Form.Item>
                    <Row justify='end'>
                        <Button
                            type='primary'
                            htmlType='submit'
                            data-testid='profile-save'
                        >{translate('Lưu thay đổi')}</Button>
                    </Row>
                </Form.Item>
            </Form>
        </Card>
    );
}

export default React.memo(UserInfoCard);
