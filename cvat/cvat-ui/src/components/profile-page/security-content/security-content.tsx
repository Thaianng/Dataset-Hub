// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import React, { useState } from 'react';
import { useSelector } from 'react-redux';
import { Link } from 'react-router-dom';
import { Card, Typography, Button } from 'antd';
import { CombinedState } from 'reducers';
import PasswordChangeCard from './password-change-card';
import ApiTokensCard from './api-tokens-card';

interface Props {
    isPasswordChangeEnabled: boolean;
}

function SecurityContent({ isPasswordChangeEnabled }: Props): JSX.Element {
    const user = useSelector((state: CombinedState) => state.auth.user);
    const [showCvatTokens, setShowCvatTokens] = useState(false);
    return (
        <div className='cvat-security-content'>
            {isPasswordChangeEnabled && <PasswordChangeCard />}
            {user?.accountType !== 'annotator' && <Card title='API key Dataset Hub' data-testid='profile-hub-api-key'>
                <Typography.Paragraph>
                    Dùng cho CLI upload, tải dữ liệu và truy cập Dataset Hub qua API.
                </Typography.Paragraph>
                <Typography.Paragraph type='secondary'>
                    {user?.isStaff ? 'Cấp lại key tại trang Tài khoản. Key chỉ hiển thị một lần sau khi cấp.' :
                        'Liên hệ admin để nhận hoặc cấp lại API key của bạn. Key được cấp theo quyền dataset của tài khoản.'}
                </Typography.Paragraph>
                {user?.isStaff && <Link to='/admin/users' className='ant-btn ant-btn-default' data-testid='profile-api-key-accounts'>Quản lý API key</Link>}
                <Button href='/api/dataset-hub/v1/client/python' data-testid='profile-download-cli'>Tải CLI</Button>
            </Card>}
            {user?.accountType !== 'annotator' && <details className='hub-profile-advanced' onToggle={(event) => setShowCvatTokens(event.currentTarget.open)}>
                <summary data-testid='profile-cvat-tokens-toggle'>Nâng cao · Token API CVAT</summary>
                <Typography.Paragraph type='secondary'>
                    Token này dùng cho tích hợp trực tiếp API CVAT. CLI Dataset Hub dùng API key ở mục bên trên.
                </Typography.Paragraph>
                {showCvatTokens && <ApiTokensCard />}
            </details>}
        </div>
    );
}

export default React.memo(SecurityContent);
