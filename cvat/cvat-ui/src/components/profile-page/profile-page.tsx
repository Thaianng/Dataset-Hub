// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import React, { useState, useEffect, useCallback } from 'react';
import { useSelector } from 'react-redux';
import { Link } from 'react-router-dom';
import { shallowEqual } from 'utils/redux';
import { CombinedState } from 'reducers';

import { UserOutlined, LockOutlined, BellOutlined } from '@ant-design/icons';
import { Col, Row } from 'antd/lib/grid';
import Typography from 'antd/lib/typography';
import Text from 'antd/lib/typography/Text';
import Menu from 'antd/lib/menu';

import { getTabFromHash } from 'utils/location-utils';
import CVATLoadingSpinner from 'components/common/loading-spinner';
import ProfileContent from './profile-content/profile-content';
import SecurityContent from './security-content/security-content';
import PrivacyConsentCard from './profile-content/privacy-consent-card';

import './styles.scss';

const { Title } = Typography;
const supportedTabs = ['profile', 'security', 'privacy-consent'];

function ProfilePageComponent(): JSX.Element {
    const { user, fetching, isPasswordChangeEnabled } = useSelector((state: CombinedState) => ({
        user: state.auth.user,
        fetching: state.auth.fetching || state.auth.apiTokens.fetching,
        isPasswordChangeEnabled: state.serverAPI.configuration.isPasswordChangeEnabled,
    }), shallowEqual);

    const [activeTab, setActiveTab] = useState(getTabFromHash(supportedTabs));

    const menuItems = [
        {
            key: 'profile',
            icon: <UserOutlined />,
            label: <Text data-testid='profile-info-tab' className='cvat-profile-page-menu-item-profile'>{translate('Thông tin cá nhân')}</Text>,
        },
        {
            key: 'security',
            icon: <LockOutlined />,
            label: <Text data-testid='profile-security-tab' className='cvat-profile-page-menu-item-security'>{user?.accountType === 'annotator' ? translate('Mật khẩu') : translate('Mật khẩu & API key')}</Text>,
        },
        {
            key: 'privacy-consent',
            icon: <BellOutlined />,
            label: <Text className='cvat-profile-page-menu-item-privacy-consent'>{translate('Quyền riêng tư')}</Text>,
        },
    ];

    const onMenuClick = useCallback((key: string): void => {
        setActiveTab(key);
    }, []);

    useEffect(() => {
        const onHashChange = (): void => setActiveTab(getTabFromHash(supportedTabs));
        window.addEventListener('hashchange', onHashChange);
        return (): void => window.removeEventListener('hashchange', onHashChange);
    }, []);

    useEffect(() => {
        window.history.replaceState(null, '', `#${activeTab}`);
    }, [activeTab]);

    const renderContent = (): JSX.Element => {
        switch (activeTab) {
            case 'security':
                return <SecurityContent isPasswordChangeEnabled={isPasswordChangeEnabled} />;
            case 'privacy-consent':
                return <PrivacyConsentCard />;
            case 'profile':
            default:
                return <ProfileContent />;
        }
    };

    return (
        <div className='cvat-profile-page' data-testid='personal-profile-page'>
            { fetching ? <CVATLoadingSpinner size='large' /> : null }
            <header className='hub-personal-profile-heading'>
                <div>
                    <Title level={2} className='cvat-profile-page-welcome'>{translate('Hồ sơ cá nhân')}</Title>
                    <Typography.Paragraph>
                        {user?.username}{` ${translate('· Thông tin và bảo mật tài khoản dùng chung cho Dataset Hub và CVAT.')}`}</Typography.Paragraph>
                </div>
                {user?.isStaff && <Link to='/admin/users' className='ant-btn ant-btn-default' data-testid='profile-manage-accounts'>{translate('Quản lý tài khoản')}</Link>}
            </header>
            <Row justify='center' align='middle' className='cvat-profile-page-wrapper'>
                <Col
                    span={24}
                    style={fetching ? {
                        pointerEvents: 'none',
                        opacity: 0.7,
                    } : {}}
                >
                    <Row>
                        <Col xs={24} md={6}>
                            <Menu
                                className='cvat-profile-page-navigation-menu'
                                selectedKeys={[activeTab]}
                                mode='inline'
                                items={menuItems}
                                onClick={({ key }) => onMenuClick(key)}
                            />
                        </Col>
                        <Col xs={24} md={18} className='cvat-profile-page-content'>
                            {renderContent()}
                        </Col>
                    </Row>
                </Col>
            </Row>
        </div>
    );
}

export default React.memo(ProfilePageComponent);
