// Copyright (C) 2021-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import React, { useCallback } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { useHistory } from 'react-router';
import dayjs from 'dayjs';
import { QuestionCircleOutlined, MoreOutlined } from '@ant-design/icons';
import Card from 'antd/lib/card';
import Meta from 'antd/lib/card/Meta';
import Paragraph from 'antd/lib/typography/Paragraph';
import Text from 'antd/lib/typography/Text';
import Button from 'antd/lib/button';
import Modal from 'antd/lib/modal';

import { shallowEqual } from 'utils/redux';
import { CombinedState } from 'reducers';
import { deleteCloudStorageAsync } from 'actions/cloud-storage-actions';
import { makeBulkOperationAsync } from 'actions/bulk-actions';
import CVATTooltip from 'components/common/cvat-tooltip';
import Preview from 'components/common/preview';
import { useContextMenuClick } from 'utils/hooks';
import CloudStorageActionsMenu from './cloud-storage-actions-menu';
import Status from './cloud-storage-status';

interface Props {
    cloudStorage: CombinedState['cloudStorages']['current'][number];
    selected: boolean;
    onClick: () => void;
}

export default function CloudStorageItemComponent(props: Readonly<Props>): JSX.Element {
    const history = useHistory();
    const dispatch = useDispatch();
    const { itemRef, handleContextMenuClick, handleContextMenuCapture } = useContextMenuClick<HTMLDivElement>();

    const { cloudStorage, selected = false, onClick = () => {} } = props;
    const {
        id,
        displayName,
        providerType,
        owner,
        createdDate,
        updatedDate,
        description,
    } = cloudStorage;

    const {
        deletes,
        selectedIds,
        currentCloudStorages,
    } = useSelector((state: CombinedState) => ({
        deletes: state.cloudStorages.activities.deletes,
        selectedIds: state.cloudStorages.selected,
        currentCloudStorages: state.cloudStorages.current,
    }), shallowEqual);
    const deleted = cloudStorage.id in deletes ? deletes[cloudStorage.id] : false;
    const isBulkMode = selectedIds.length > 1;

    const style: React.CSSProperties = {};
    if (deleted) {
        style.pointerEvents = 'none';
        style.opacity = 0.5;
    }
    const cardClassName = `cvat-cloud-storage-item${selected ? ' cvat-item-selected' : ''}`;

    const onUpdate = useCallback(() => {
        history.push(`/cloudstorages/update/${id}`);
    }, []);

    const onDelete = useCallback(() => {
        const cloudStoragesToDelete = currentCloudStorages.filter((storage) => selectedIds.includes(storage.id));
        Modal.confirm({
            title: isBulkMode ?
                formatMessage('Delete {0} selected cloud storages', [String(cloudStoragesToDelete.length)]) :
                translate('Please, confirm your action'),
            content: isBulkMode ?
                translate('All selected cloud storages will be permanently removed. Continue?') :
                formatMessage('You are going to remove the cloudstorage "{0}". Continue?', [String(displayName)]),
            className: 'cvat-modal-confirm-delete-cloud-storage',
            onOk: () => {
                dispatch(makeBulkOperationAsync(
                    cloudStoragesToDelete.length ? cloudStoragesToDelete : [cloudStorage],
                    async (storage) => {
                        await dispatch(deleteCloudStorageAsync(storage));
                    },
                    (storage, idx, total) => formatMessage('Deleting cloud storage #{0} ({1}/{2})', [String(storage.id), String(idx + 1), String(total)]),
                ));
            },
            okButtonProps: {
                type: 'primary',
                danger: true,
            },
            okText: isBulkMode ? translate('Delete selected') : translate('Delete'),
        });
    }, [cloudStorage, currentCloudStorages, selectedIds, isBulkMode, displayName]);

    const card = (
        <Card
            ref={itemRef}
            cover={(
                <>
                    <Preview
                        cloudStorage={cloudStorage}
                        loadingClassName='cvat-cloud-storage-item-loading-preview'
                        emptyPreviewClassName='cvat-cloud-storage-item-empty-preview'
                        previewClassName='cvat-cloud-storage-item-preview'
                    />
                    {description ? (
                        <CVATTooltip overlay={description}>
                            <QuestionCircleOutlined className='cvat-cloud-storage-description-icon' />
                        </CVATTooltip>
                    ) : null}
                </>
            )}
            size='small'
            style={style}
            className={cardClassName}
            hoverable
            onClick={onClick}
            onContextMenuCapture={handleContextMenuCapture}
        >
            <Meta
                title={(
                    <Paragraph ellipsis={{ tooltip: displayName }}>
                        <Text strong>{`#${id}: `}</Text>
                        <Text>{displayName}</Text>
                    </Paragraph>
                )}
                description={(
                    <>
                        <Paragraph>
                            <Text type='secondary'>{`${translate('Provider:')} `}</Text>
                            <Text>{providerType}</Text>
                        </Paragraph>
                        <Paragraph>
                            <Text type='secondary'>{`${translate('Created')} `}</Text>
                            {owner ? <Text type='secondary'>{formatMessage('by {0}', [String(owner.username)])}</Text> : null}
                            <Text type='secondary'>{` ${translate('on')} `}</Text>
                            <Text type='secondary'>{dayjs(createdDate).format('MMMM Do YYYY')}</Text>
                        </Paragraph>
                        <Paragraph>
                            <Text type='secondary'>{`${translate('Last updated')} `}</Text>
                            <Text type='secondary'>{dayjs(updatedDate).fromNow()}</Text>
                        </Paragraph>
                        <Status cloudStorage={cloudStorage} />
                        <Button
                            type='link'
                            size='large'
                            onClick={handleContextMenuClick}
                            className='cvat-cloud-storage-item-menu-button cvat-actions-menu-button'
                        >
                            <MoreOutlined className='cvat-menu-icon' />
                        </Button>
                    </>
                )}
            />
        </Card>
    );

    return (
        <CloudStorageActionsMenu
            onUpdate={onUpdate}
            onDelete={onDelete}
            selectedIds={selectedIds}
            dropdownTrigger={['contextMenu']}
            triggerElement={card}
        />
    );
}
