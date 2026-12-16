// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import './styles.scss';
import React, { useCallback, useEffect } from 'react';
import LanguageSelector from 'i18n/language-selector';
import { connect } from 'react-redux';
import { useHistory, useLocation } from 'react-router';
import { Row, Col } from 'antd/lib/grid';
import { MenuProps } from 'antd/lib/menu';
import {
    SettingOutlined,
    InfoCircleOutlined,
    LoadingOutlined,
    LogoutOutlined,
    CaretDownOutlined,
    UserOutlined,
    TeamOutlined,
    PlusOutlined,
    MailOutlined,
    DownloadOutlined,
    SwapOutlined,
} from '@ant-design/icons';
import Layout from 'antd/lib/layout';
import Button from 'antd/lib/button';
import Dropdown from 'antd/lib/dropdown';
import Modal from 'antd/lib/modal';
import Switch from 'antd/lib/switch';
import Text from 'antd/lib/typography/Text';

import config from 'config';

import { Organization } from 'cvat-core-wrapper';
import { switchSettingsModalVisible as switchSettingsModalVisibleAction } from 'actions/settings-actions';
import { logoutAsync } from 'actions/auth-actions';
import { shortcutsActions, registerComponentShortcuts } from 'actions/shortcuts-actions';
import { getOrganizationsAsync, organizationActions } from 'actions/organization-actions';
import { AboutState, CombinedState } from 'reducers';
import { useIsMounted, usePlugins } from 'utils/hooks';
import GlobalHotKeys, { KeyMap } from 'utils/mousetrap-react';
import { ShortcutScope } from 'utils/enums';
import { subKeyMap } from 'utils/component-subkeymap';
import ReviewNotifications from '../dataset-hub/components/ReviewNotifications';
import SettingsModal from './settings-modal/settings-modal';

interface StateToProps {
    user: any;
    about: AboutState;
    keyMap: KeyMap;
    switchSettingsShortcut: string;
    settingsModalVisible: boolean;
    shortcutsModalVisible: boolean;
    changePasswordDialogShown: boolean;
    logoutFetching: boolean;
    organizationFetching: boolean;
    currentOrganization: any | null;
    organizationsList: Organization[];
    organizationsListFetching: boolean;
    organizationsListSearch: string;
    organizationsListPage: number;
}

interface DispatchToProps {
    onLogout: () => void;
    switchSettingsModalVisible: (visible: boolean) => void;
    switchShortcutsModalVisible: (visible: boolean) => void;
    fetchOrganizations: () => void;
    openSelectOrganizationModal: (onSelectOrgCallback: (org: Organization | null) => void) => void;
}

const componentShortcuts = {
    SWITCH_SHORTCUTS: {
        name: translate('Show shortcuts'),
        description: translate('Open/hide the list of available shortcuts'),
        sequences: ['f1'],
        scope: ShortcutScope.GENERAL,
    },
    SWITCH_SETTINGS: {
        name: translate('Show settings'),
        description: translate('Open/hide settings dialog'),
        sequences: ['f2'],
        scope: ShortcutScope.GENERAL,
    },
};

registerComponentShortcuts(componentShortcuts);

function mapStateToProps(state: CombinedState): StateToProps {
    const {
        auth: {
            user,
            fetching: logoutFetching,
            showChangePasswordDialog: changePasswordDialogShown,
        },
        about,
        shortcuts: { normalizedKeyMap, keyMap, visibleShortcutsHelp: shortcutsModalVisible },
        settings: { showDialog: settingsModalVisible },
        organizations: {
            fetching: organizationFetching,
            current: currentOrganization,
            currentArray: organizationsList,
            currentArrayFetching: organizationsListFetching,
            gettingQuery: {
                search: organizationsListSearch,
                page: organizationsListPage,
            },
        },
    } = state;

    return {
        user,
        about,
        switchSettingsShortcut: normalizedKeyMap.SWITCH_SETTINGS,
        keyMap,
        settingsModalVisible,
        shortcutsModalVisible,
        changePasswordDialogShown,
        logoutFetching,
        organizationFetching,
        currentOrganization,
        organizationsList,
        organizationsListFetching,
        organizationsListSearch,
        organizationsListPage,
    };
}

function mapDispatchToProps(dispatch: any): DispatchToProps {
    return {
        onLogout: (): void => dispatch(logoutAsync()),
        switchShortcutsModalVisible: (visible: boolean): void => dispatch(
            shortcutsActions.switchShortcutsModalVisible(visible),
        ),
        switchSettingsModalVisible: (visible: boolean): void => dispatch(
            switchSettingsModalVisibleAction(visible),
        ),
        fetchOrganizations: (): void => dispatch(
            getOrganizationsAsync({}),
        ),
        openSelectOrganizationModal: (
            onSelectOrgCallback: (org: Organization | null) => void,
        ): void => dispatch(
            organizationActions.openSelectOrganizationModal(onSelectOrgCallback),
        ),
    };
}

type Props = StateToProps & DispatchToProps;

function HeaderComponent(props: Props): JSX.Element {
    const {
        user,
        about,
        keyMap,
        logoutFetching,
        settingsModalVisible,
        shortcutsModalVisible,
        switchSettingsShortcut,
        organizationFetching,
        currentOrganization,
        organizationsList,
        organizationsListFetching,
        organizationsListSearch,
        organizationsListPage,
        switchSettingsModalVisible,
        switchShortcutsModalVisible,
        fetchOrganizations,
        openSelectOrganizationModal,
    } = props;

    const {
        CHANGELOG_URL, LICENSE_URL, DISCORD_URL,
    } = config;

    const isMounted = useIsMounted();

    useEffect(() => {
        if (isMounted() && user.accountType !== 'annotator') {
            fetchOrganizations();
        }
    }, []);

    const history = useHistory();
    const location = useLocation();

    const handlers: Record<keyof typeof componentShortcuts, (event?: KeyboardEvent) => void> = {
        SWITCH_SHORTCUTS: (event: KeyboardEvent | undefined) => {
            if (event) event.preventDefault();
            if (!settingsModalVisible) {
                switchShortcutsModalVisible(!shortcutsModalVisible);
            }
        },
        SWITCH_SETTINGS: (event: KeyboardEvent | undefined) => {
            if (event) event.preventDefault();
            if (!shortcutsModalVisible) {
                switchSettingsModalVisible(!settingsModalVisible);
            }
        },
    };

    const aboutPlugins = usePlugins((state: CombinedState) => state.plugins.components.about.links.items, props);
    const aboutLinks: [JSX.Element, number][] = [];
    aboutLinks.push([(
        <Col key='changelog'>
            <a href={CHANGELOG_URL} target='_blank' rel='noopener noreferrer'>{translate('What\'s new?')}</a>
        </Col>
    ), 0]);
    aboutLinks.push([(
        <Col key='license'>
            <a href={LICENSE_URL} target='_blank' rel='noopener noreferrer'>{translate('MIT License')}</a>
        </Col>
    ), 10]);
    aboutLinks.push([(
        <Col key='discord'>
            <a href={DISCORD_URL} target='_blank' rel='noopener noreferrer'>{translate('Find us on Discord')}</a>
        </Col>
    ), 20]);

    aboutLinks.push(...aboutPlugins.map(({ component: Component, weight }, index: number) => (
        [<Component key={index} targetProps={props} />, weight] as [JSX.Element, number]
    )));

    const showAboutModal = useCallback((): void => {
        Modal.info({
            title: `${about.server.name}`,
            content: (
                <div>
                    <p>{`${about.server.description}`}</p>
                    <p>
                        <Text strong>{translate('Server version:')}</Text>
                        <Text type='secondary'>{` ${about.server.version}`}</Text>
                    </p>
                    <p>
                        <Text strong>{translate('UI version:')}</Text>
                        <Text type='secondary'>{` ${about.packageVersion.ui}`}</Text>
                    </p>
                    <Row justify='space-around'>
                        { aboutLinks.sort((item1, item2) => item1[1] - item2[1])
                            .map((item) => item[0]) }
                    </Row>
                </div>
            ),
            width: 800,
            okButtonProps: {
                style: {
                    width: '100px',
                },
            },
        });
    }, [about]);

    const closeSettings = useCallback(() => {
        switchSettingsModalVisible(false);
    }, []);

    const resetOrganization = (): void => {
        localStorage.removeItem('currentOrganization');
        if (/(webhooks)|(\d+)/.test(window.location.pathname)) {
            window.location.pathname = '/';
        } else {
            window.location.reload();
        }
    };

    const setNewOrganization = (organization: Organization | null): void => {
        if (currentOrganization && !organization) {
            resetOrganization();
        } else if (organization && (!currentOrganization || currentOrganization.slug !== organization.slug)) {
            localStorage.setItem('currentOrganization', organization.slug);
            if (/\d+/.test(window.location.pathname)) {
                // a resource is opened (task/job/etc.)
                window.location.pathname = '/';
            } else {
                window.location.reload();
            }
        }
    };

    const plugins = usePlugins((state: CombinedState) => state.plugins.components.header.userMenu.items, props);

    const annotator = user.accountType === 'annotator' || !!user.partner;
    const isDatasetHub = !annotator &&
         /^\/(datasets|admin\/(users|partners|audit)|profile|training(?:\/|$)|infer(?:\/|$)|docs(?:\/|$))/.test(location.pathname);
    let workspaceHome = '/projects';
    if (user.partner) workspaceHome = '/partner';
    else if (annotator) workspaceHome = '/jobs';
    else if (isDatasetHub) workspaceHome = '/datasets';
    const menuItems: [NonNullable<MenuProps['items']>[0], number][] = [];
    menuItems.push([{
        key: 'profile',
        icon: <UserOutlined />,
        onClick: (): void => {
            history.push('/profile');
        },
        label: <span data-testid='header-personal-profile'>{translate('Hồ sơ cá nhân')}</span>,
    }, 10]);

    if (isDatasetHub) {
        menuItems.push([{
            key: 'dataset_hub_cli',
            icon: <DownloadOutlined />,
            onClick: (): void => {
                window.location.assign('/api/dataset-hub/v1/client/python');
            },
            label: <span data-testid='hub-download-cli'>{translate('Tải Dataset Hub CLI')}</span>,
        }, 15]);
    }

    const viewType: 'menu' | 'list' = (organizationsList?.length || 0) > 5 ? 'list' : 'menu';

    menuItems.push([{
        key: 'organization',
        icon: organizationFetching || organizationsListFetching ? <LoadingOutlined /> : <TeamOutlined />,
        label: translate('Organization'),
        disabled: organizationFetching || organizationsListFetching,
        children: [
            ...(currentOrganization ? [{
                key: 'open_organization',
                icon: <SettingOutlined />,
                label: translate('Settings'),
                className: 'cvat-header-menu-open-organization',
                onClick: () => history.push('/organization'),
            }] : []), {
                key: 'invitations',
                icon: <MailOutlined />,
                label: translate('Invitations'),
                className: 'cvat-header-menu-organization-invitations-item',
                onClick: () => history.push('/invitations'),
            }, {
                key: 'create_organization',
                icon: <PlusOutlined />,
                label: translate('Create'),
                className: 'cvat-header-menu-create-organization',
                onClick: () => history.push('/organizations/create'),
            },
            ...(!!organizationsList && viewType === 'list' ? [{
                key: 'switch_organization',
                label: translate('Switch organization'),
                onClick: () => {
                    openSelectOrganizationModal(setNewOrganization);
                },
            }] : []),
            ...(!!organizationsList && viewType === 'menu' ? [{
                type: 'divider' as const,
            }, {
                key: '$personal',
                label: translate('Personal workspace'),
                className: !currentOrganization ? 'cvat-header-menu-active-organization-item' :
                    'cvat-header-menu-organization-item',
                onClick: resetOrganization,
            }, ...organizationsList.map((organization: Organization) => ({
                key: organization.slug,
                onClick: () => setNewOrganization(organization),
                className: currentOrganization?.slug === organization.slug ?
                    'cvat-header-menu-active-organization-item' : 'cvat-header-menu-organization-item',
                label: organization.slug,
            }))] : []),
        ],
    }, 20]);

    menuItems.push([{
        key: 'settings',
        icon: <SettingOutlined />,
        onClick: () => switchSettingsModalVisible(true),
        title: formatMessage('Press {0} to switch', [String(switchSettingsShortcut)]),
        label: translate('Settings'),
    }, 30]);

    menuItems.push([{
        key: 'about',
        icon: <InfoCircleOutlined />,
        onClick: () => showAboutModal(),
        label: translate('About'),
    }, 40]);

    menuItems.push([{
        key: 'switch-account',
        icon: <SwapOutlined />,
        onClick: () => history.push(`/auth/logout?mode=switch&next=${encodeURIComponent(workspaceHome)}`),
        label: <span data-testid='switch-account'>{translate('Đổi tài khoản')}</span>,
        disabled: logoutFetching,
    }, 49]);

    menuItems.push([{
        key: 'logout',
        icon: logoutFetching ? <LoadingOutlined /> : <LogoutOutlined />,
        onClick: () => history.push(`/auth/logout?next=${encodeURIComponent(workspaceHome)}`),
        label: <span data-testid='logout-all'>{translate('Đăng xuất')}</span>,
        disabled: logoutFetching,
    }, 50]);

    menuItems.push(...plugins
        .map(({ component, weight }): typeof menuItems[0] => [
            (component as (pluginProps?: any) => NonNullable<MenuProps['items']>[0])({ targetProps: props }),
            weight,
        ]),
    );

    const getButtonClassName = (value: string, highlightable = true): string => {
        // eslint-disable-next-line security/detect-non-literal-regexp
        const regex = new RegExp(`${value}$`);
        const baseClass = `cvat-header-${value}-button cvat-header-button`;
        return highlightable && location.pathname.match(regex) ?
            `${baseClass} cvat-active-header-button` : baseClass;
    };
    const getHubButtonClassName = (path: string): string => (location.pathname === path ?
        'cvat-header-button cvat-active-header-button' : 'cvat-header-button');

    const workspaceNavigation: JSX.Element = isDatasetHub ? (
        <>
            <Button type='link' className={getHubButtonClassName('/datasets')} data-testid='hub-datasets'
                aria-current={location.pathname === '/datasets' ? 'page' : undefined}
                onClick={() => history.push('/datasets')}>{translate('Danh sách dataset')}</Button>
            <Button type='link' className={getHubButtonClassName('/docs/guide')} data-testid='hub-guide'
                aria-current={location.pathname === '/docs/guide' ? 'page' : undefined}
                onClick={() => history.push('/docs/guide')}>{translate('Hướng dẫn')}</Button>
            {(user.isSuperuser || user.accountType === 'admin_hub') && <Button type='link' className={getHubButtonClassName('/admin/partners')} data-testid='hub-partners' onClick={() => history.push('/admin/partners')}>{translate('Đối tác')}</Button>}
            {!user.isSuperuser && user.accountType === 'user_hub' && <Button type='link' className={getHubButtonClassName('/acceptance')}
                data-testid='hub-acceptance' aria-current={location.pathname === '/acceptance' ? 'page' : undefined}
                onClick={() => history.push('/acceptance')}>{translate('Nghiệm thu')}</Button>}
            {user.isStaff && <Button type='link' className={getHubButtonClassName('/training')}
                data-testid='hub-training'
                aria-current={location.pathname === '/training' ? 'page' : undefined}
                onClick={() => history.push('/training')}>{translate('Training')}</Button>}
            {user.isStaff && <Button type='link' className={getHubButtonClassName('/infer')}
                data-testid='hub-infer'
                aria-current={location.pathname === '/infer' ? 'page' : undefined}
                onClick={() => history.push('/infer')}>{translate('Infer')}</Button>}
            <Button type='link' className={getHubButtonClassName('/datasets/trash')} data-testid='hub-trash'
                aria-current={location.pathname === '/datasets/trash' ? 'page' : undefined}
                onClick={() => history.push('/datasets/trash')}>{translate('Thùng rác')}</Button>
            <Button type='primary' data-testid='hub-create-dataset' onClick={() => history.push('/datasets/new')}>{translate('Tạo dataset')}</Button>
        </>
    ) : <>
        <Button
            className={getButtonClassName('projects')}
            type='link'
            value='projects'
            href='/projects?page=1'
            onClick={(event: React.MouseEvent): void => {
                event.preventDefault();
                history.push('/projects');
            }}
        >{translate('Projects')}</Button>
        <Button
            className={getButtonClassName('tasks')}
            type='link'
            value='tasks'
            href='/tasks?page=1'
            onClick={(event: React.MouseEvent): void => {
                event.preventDefault();
                history.push('/tasks');
            }}
        >{translate('Tasks')}</Button>
        <Button
            className={getButtonClassName('jobs')}
            type='link'
            value='jobs'
            href='/jobs?page=1'
            onClick={(event: React.MouseEvent): void => {
                event.preventDefault();
                history.push('/jobs');
            }}
        >{translate('Jobs')}</Button>
        <Button
            className={getButtonClassName('requests')}
            type='link'
            value='requests'
            href='/requests?page=1'
            onClick={(event: React.MouseEvent): void => {
                event.preventDefault();
                history.push('/requests');
            }}
        >{translate('Requests')}</Button>
        <Button
            className={getButtonClassName('models')}
            type='link'
            value='models'
            href='/models'
            onClick={(event: React.MouseEvent): void => {
                event.preventDefault();
                history.push('/models');
            }}
        >{translate('Models')}</Button>
    </>;

    return (
        <Layout.Header className='cvat-header cvat-brand-header'>
            <GlobalHotKeys keyMap={subKeyMap(componentShortcuts, keyMap)} handlers={handlers} />
            <div className='cvat-left-header'>
                <Button type='link' href={workspaceHome} className='cvat-header-button' data-testid='hub-home'
                    title={translate('Về trang chủ DHaA')}
                    onClick={(event: React.MouseEvent): void => {
                        event.preventDefault();
                        history.push(workspaceHome);
                    }}>
                    DHaA
                </Button>
                {!annotator && <Switch
                    aria-label={translate('Chuyển giữa Dataset Hub và DHaA Annotation')}
                    checked={!isDatasetHub}
                    checkedChildren='DHaA'
                    className='cvat-workspace-switch'
                    data-testid='workspace-switch'
                    unCheckedChildren='HUB'
                    onChange={(checked: boolean): void => history.push(checked ? '/projects' : '/datasets')}
                />}
                {annotator ? <Button type='link' className='cvat-header-button' data-testid='annotator-my-jobs'
                    onClick={() => history.push(workspaceHome)}>{user.partner ? translate('Không gian đối tác') : translate('Việc của tôi')}</Button> : workspaceNavigation}
                {user.isStaff && <Button type='link' className={isDatasetHub ?
                    getHubButtonClassName('/admin/users') : 'cvat-header-button'}
                aria-current={location.pathname === '/admin/users' ? 'page' : undefined} data-testid='hub-accounts'
                onClick={() => history.push('/admin/users')}>{translate('Tài khoản')}</Button>}
                {user.isStaff && <Button type='link' className={isDatasetHub ?
                    getHubButtonClassName('/admin/audit') : 'cvat-header-button'}
                aria-current={location.pathname === '/admin/audit' ? 'page' : undefined} data-testid='hub-audit'
                onClick={() => history.push('/admin/audit')}>{translate('Nhật ký')}</Button>}
            </div>
            <div className='cvat-right-header'>
                <LanguageSelector />
                <ReviewNotifications key={user.id} administrator={!!user.isStaff} />
                <Dropdown
                    trigger={['click']}
                    destroyPopupOnHide
                    placement='bottomRight'
                    menu={{
                        items: menuItems.sort((menuItem1, menuItem2) => menuItem1[1] - menuItem2[1])
                            .map((menuItem) => menuItem[0]).filter((item) => !annotator || ['profile',
                                'switch-account', 'logout'].includes(String(item?.key))),
                        triggerSubMenuAction: 'click',
                        className: 'cvat-header-menu',
                    }}
                    className='cvat-header-menu-user-dropdown'
                    onOpenChange={(open: boolean) => {
                        if (open && (organizationsListSearch || organizationsListPage !== 1)) {
                            fetchOrganizations();
                        }
                    }}
                >
                    <span className='cvat-header-user-trigger' data-testid='header-user-menu'>
                        <span className='cvat-header-user-avatar' aria-hidden='true'>
                            {user.username.slice(0, 1).toUpperCase()}
                        </span>
                        <span className='cvat-header-user-copy'>
                            <Text strong className='cvat-header-menu-user-dropdown-user' title={user.username}>
                                {user.username}
                            </Text>
                            { currentOrganization ? (
                                <Text className='cvat-header-menu-user-dropdown-organization' title={
                                    currentOrganization.slug}>
                                    {currentOrganization.slug}
                                </Text>
                            ) : null }
                        </span>
                        <CaretDownOutlined className='cvat-header-dropdown-icon' />
                    </span>
                </Dropdown>
            </div>
            <SettingsModal visible={settingsModalVisible} onClose={closeSettings} />
        </Layout.Header>
    );
}

export default connect(mapStateToProps, mapDispatchToProps)(React.memo(HeaderComponent));
