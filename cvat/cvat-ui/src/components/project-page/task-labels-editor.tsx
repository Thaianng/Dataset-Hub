// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import React, { useEffect, useState } from 'react';
import {
    Alert, Button, Empty, Input, Modal, Pagination, Skeleton, Tabs, Tooltip, message,
} from 'antd';
import {
    AppstoreOutlined, BorderOutlined, DeleteOutlined, EditOutlined, ExportOutlined, FileTextOutlined,
    FontSizeOutlined, PlusOutlined, QuestionCircleOutlined, ScissorOutlined, SearchOutlined,
    SortAscendingOutlined, SortDescendingOutlined, TagsOutlined,
} from '@ant-design/icons';
import { Label, LabelType, SerializedLabel } from 'cvat-core-wrapper';
import LabelsEditor, { transformLabel } from 'components/labels-editor/labels-editor';
import RawViewer from 'components/labels-editor/raw-viewer';
import ConstructorCreator from 'components/labels-editor/constructor-creator';
import { CreatorType } from 'components/labels-editor/constructor-viewer';
import { CVATProjectLabelSettings, getCVATProjectLabelSettings } from 'components/dataset-hub/api/client';
import {
    AnnotationTask, annotationTaskNames, availableAnnotationTasks, labelTasks,
} from 'utils/annotation-task';
import TaskLabelForm, { LabelDraft, LabelTask } from './task-label-form';
import './task-labels-editor.scss';

type SettingsState = { status: 'loading' } | { status: 'error'; error: string } |
    { status: 'loaded'; value: CVATProjectLabelSettings | null };

const taskIcons: Record<AnnotationTask, JSX.Element> = {
    all: <AppstoreOutlined />,
    kie: <FileTextOutlined />,
    detection: <BorderOutlined />,
    ocr: <FontSizeOutlined />,
    qa: <QuestionCircleOutlined />,
    segmentation: <ScissorOutlined />,
    classification: <TagsOutlined />,
};

function searchText(value: string): string {
    return value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[đĐ]/g, 'd').toLocaleLowerCase();
}

function labelGeometry(label: Label): string {
    if (labelTasks(label)[0] === 'kie') return translate('Toàn ảnh / box');
    if (['QA', 'OCR'].includes(label.name)) return translate('Toàn ảnh');
    const names: Record<LabelType, string> = {
        tag: translate('Toàn ảnh'),
        any: translate('Linh hoạt'),
        rectangle: translate('Bounding box'),
        ellipse: 'Ellipse',
        polygon: 'Polygon',
        polyline: translate('Đường'),
        points: translate('Điểm'),
        mask: 'Mask',
        skeleton: 'Skeleton',
        cuboid: 'Cuboid',
    };
    return names[label.type];
}

function LabelManager({ labels, settings, onSubmit }: {
    labels: Label[]; settings: CVATProjectLabelSettings; onSubmit(labels: SerializedLabel[]): Promise<void>;
}): JSX.Element {
    const [task, setTask] = useState<AnnotationTask>('all');
    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState(9);
    const [order, setOrder] = useState<'source' | 'ascend' | 'descend'>('source');
    const [creator, setCreator] = useState<CreatorType | null>(null);
    const [search, setSearch] = useState('');
    const [draft, setDraft] = useState<LabelDraft | null>(null);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');
    const tasks = availableAnnotationTasks(labels, [], settings.task_categories);
    const editableTasks = tasks.filter((item): item is LabelTask => item !== 'all');
    const listed = labels.filter((label) => label.name !== 'KIE');
    const fieldKey = (label: Label): string => label.attributes.find((attr) => attr.name === 'kie_key')?.defaultValue ?? '';
    const needle = searchText(search.trim());
    const scoped = listed.filter((label) => task === 'all' || labelTasks(label).includes(task));
    const filtered = scoped.filter((label) => searchText(`${label.name} ${fieldKey(label)}`).includes(needle));
    const addLabel = task === 'kie' ? translate('Thêm trường') : translate('Thêm nhãn');
    const ordered = order === 'source' ? filtered : [...filtered].sort((first, second) => (
        first.name.localeCompare(second.name, 'vi') * (order === 'ascend' ? 1 : -1)
    ));
    const visible = ordered.slice((page - 1) * pageSize, page * pageSize);
    let emptyDescription = translate('Chưa có nhãn. Chọn “Thêm nhãn” để bắt đầu.');
    if (task !== 'all') emptyDescription = formatMessage('Chưa có nhãn {0}. Chọn “{1}” để bắt đầu.', [String(annotationTaskNames[task]), String(addLabel)]);
    if (draft) emptyDescription = translate('Nhãn mới sẽ xuất hiện tại đây sau khi lưu.');
    if (needle) emptyDescription = translate('Không tìm thấy nhãn. Thử tên khác hoặc xóa từ khóa.');
    const singletonExists = ['ocr', 'qa'].includes(task) && listed.some((label) => labelTasks(label).includes(task));
    const create = (): void => {
        const selected = task === 'all' ? editableTasks[0] : task;
        if (!selected) throw new Error(translate('Chọn task cho dataset trong Hub trước khi tạo nhãn.'));
        setError('');
        setDraft({ task: selected, label: null });
    };
    const submit = async (definitions: SerializedLabel[]): Promise<void> => {
        setSaving(true);
        try { await onSubmit(definitions); } finally { setSaving(false); }
    };
    const save = async (definition: SerializedLabel): Promise<void> => {
        const original = labels.map((label) => label.toJSON());
        const next = definition.id === undefined ? [...original, definition] :
            original.map((label) => (label.id === definition.id ? definition : label));
        await submit(next);
        setSearch('');
        setPage(1);
        setTask(draft ? draft.task : 'all');
        setDraft(null);
        message.success(definition.id === undefined ? translate('Đã tạo nhãn.') : translate('Đã lưu nhãn.'));
    };
    const remove = (label: Label): void => {
        Modal.confirm({
            title: formatMessage('Xóa nhãn “{0}”?', [String(label.name)]),
            content: translate('Các annotation dùng nhãn này sẽ bị xóa khỏi CVAT. Các phiên bản đã chốt trên Hub được giữ nguyên.'),
            okText: translate('Xóa nhãn'),
            cancelText: translate('Hủy'),
            okType: 'danger',
            okButtonProps: { 'data-testid': 'task-label-delete-confirm' } as React.ComponentProps<typeof Button>,
            onOk: async (): Promise<void> => {
                setError('');
                try {
                    await submit(labels.filter((item) => item.id !== label.id).map((item) => item.toJSON()));
                    setPage(1);
                    message.success(translate('Đã xóa nhãn.'));
                } catch (reason) {
                    setError(String(reason));
                    throw reason;
                }
            },
        });
    };
    return <section className='cvat-task-labels-editor' data-testid='task-labels-editor'>
        <header className='cvat-task-labels-heading'>
            <div>
                <h3>{`${translate('Bộ nhãn')} `}<span>{listed.length}</span></h3>
            </div>
            <div className='cvat-task-labels-actions'>
                <a href={`/datasets/${settings.dataset_id}?tab=info`} target='_blank' rel='noopener noreferrer'
                    data-testid='task-label-dataset'>{`${translate('Thông tin dataset')} `}<ExportOutlined /></a>
            </div>
        </header>
        {error && <Alert type='error' showIcon message={error} />}
        <Tabs activeKey={task} onChange={(value) => { setTask(value as AnnotationTask); setPage(1); }}
            items={tasks.map((item) => ({
                key: item,
                disabled: saving || !!draft || !!creator,
                label: <span className='cvat-task-label-tab' data-testid={`task-label-filter-${item}`}>
                    {taskIcons[item]}{annotationTaskNames[item]}
                    <span className='cvat-task-label-count'>{item === 'all' ? listed.length :
                        listed.filter((label) => labelTasks(label).includes(item)).length}</span>
                </span>,
            }))} />
        <div className='cvat-task-label-search'>
            <Input prefix={<SearchOutlined />} value={search} allowClear data-testid='task-label-search'
                aria-label={translate('Tìm tên nhãn hoặc khóa KIE')} placeholder={translate('Tìm tên nhãn hoặc khóa trường KIE…')}
                onChange={(event) => { setSearch(event.target.value); setPage(1); }} />
            <Tooltip title={singletonExists ? formatMessage('{0} chỉ cần một nhãn nội dung.', [String(annotationTaskNames[task])]) : null}>
                <Button type='primary' icon={<PlusOutlined />} data-testid='task-label-add'
                    disabled={!settings.can_edit || saving || !!draft || !!creator || singletonExists ||
                        !editableTasks.length}
                    onClick={create}>{addLabel}</Button>
            </Tooltip>
        </div>
        {draft && <TaskLabelForm key={`${draft.task}-${draft.label?.id ?? 'new'}`} draft={draft} labels={labels}
            tasks={editableTasks} saving={saving} onTask={(next) => setDraft({ task: next, label: null })}
            onSave={save} onCancel={() => setDraft(null)} />}
        <div className='cvat-task-label-list-caption'>
            <span>{task === 'kie' ? translate('Trường KIE · Toàn ảnh hoặc box') : annotationTaskNames[task]}</span>
            <span role='status' data-testid='task-label-result-count'>
                {filtered.length}{needle ? ` / ${scoped.length}` : ''}{` ${translate('nhãn')}`}</span>
        </div>
        <div className='cvat-task-label-grid-toolbar'>
            <Button type='text' data-testid='task-label-sort-name'
                icon={order === 'descend' ? <SortDescendingOutlined /> : <SortAscendingOutlined />}
                onClick={() => { setOrder(order === 'ascend' ? 'descend' : 'ascend'); setPage(1); }}>
                {order === 'descend' ? translate('Tên Z–A') : translate('Tên A–Z')}
            </Button>
        </div>
        {visible.length ? <ul className='cvat-task-label-grid' data-testid='task-label-grid'>
            {visible.map((label) => <li key={label.id} data-testid={`task-label-row-${label.id}`}>
                <div className='cvat-task-label-name'>
                    <span className='cvat-task-label-dot' style={{ backgroundColor: label.color }} />
                    <strong title={label.name}>{label.name}</strong>
                </div>
                {fieldKey(label) && fieldKey(label) !== label.name &&
                    <code className='cvat-task-label-key' title={fieldKey(label)}>{fieldKey(label)}</code>}
                <div className='cvat-task-label-grid-meta'>
                    <span>{task === 'all' ? labelTasks(label).map((item) => annotationTaskNames[item]).join(' · ') :
                        labelGeometry(label)}</span>
                    <div className='cvat-task-label-row-actions'>
                        <Tooltip title={translate('Sửa nhãn')}>
                            <Button type='text' icon={<EditOutlined />} aria-label={formatMessage('Sửa nhãn {0}', [String(label.name)])}
                                data-testid={`task-label-edit-${label.id}`}
                                disabled={!settings.can_edit || saving || !!draft || !!creator}
                                onClick={() => { setError(''); setDraft({ task: labelTasks(label)[0] as LabelTask, label }); }} />
                        </Tooltip>
                        <Tooltip title={translate('Xóa nhãn')}>
                            <Button type='text' danger icon={<DeleteOutlined />} aria-label={formatMessage('Xóa nhãn {0}', [String(label.name)])}
                                data-testid={`task-label-delete-${label.id}`}
                                disabled={!settings.can_edit || saving || !!draft || !!creator}
                                onClick={() => remove(label)} />
                        </Tooltip>
                    </div>
                </div>
            </li>)}
        </ul> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyDescription}>
            {needle && <Button data-testid='task-label-reset-search' onClick={() => { setSearch(''); setPage(1); }}>{translate('Xóa tìm kiếm')}</Button>}
        </Empty>}
        <Pagination current={page} pageSize={pageSize} total={filtered.length} showSizeChanger={filtered.length > 9}
            pageSizeOptions={[9, 18, 36]} hideOnSinglePage={filtered.length <= 9}
            showTotal={(total, range) => formatMessage('{0}–{1} / {2} nhãn', [String(range[0]), String(range[1]), String(total)])}
            locale={{ items_per_page: '/ trang' }} onChange={(nextPage, nextSize) => {
                setPage(nextSize === pageSize ? nextPage : 1); setPageSize(nextSize);
            }} />
        {settings.can_edit && !draft && <details className='cvat-task-label-advanced'>
            <summary>{translate('Cấu hình nâng cao')}</summary>
            <div className='cvat-task-label-native-actions'>
                <Button disabled={saving || !!creator} onClick={() => setCreator('skeleton')}>{translate('Setup skeleton')}</Button>
                <Button disabled={saving || !!creator} onClick={() => setCreator('model')}>{translate('From model')}</Button>
            </div>
            {creator && <ConstructorCreator creatorType={creator} labelNames={labels.map((label) => label.name)}
                onCancel={() => setCreator(null)} onCreate={(definition) => {
                    save(transformLabel(definition, []))
                        .then(() => setCreator(null)).catch((reason) => setError(String(reason)));
                }} />}
            <details>
                <summary>{translate('Raw · JSON')}</summary>
                <RawViewer labels={labels.map((label) => label.toJSON())} submitting={saving}
                    onSubmit={(definitions) => {
                        submit(definitions.map((label) => transformLabel(label, labels.map((item) => item.toJSON()))))
                            .catch((reason) => setError(String(reason)));
                    }} />
            </details>
        </details>}
    </section>;
}

export default function TaskLabelsEditor({ projectId, labels, onSubmit }: {
    projectId: number; labels: Label[]; onSubmit(labels: SerializedLabel[]): Promise<void>;
}): JSX.Element {
    const [settings, setSettings] = useState<SettingsState>({ status: 'loading' });
    const [retry, setRetry] = useState(0);
    useEffect(() => {
        const controller = new AbortController();
        setSettings({ status: 'loading' });
        getCVATProjectLabelSettings(projectId, controller.signal)
            .then((value) => {
                if (!controller.signal.aborted) setSettings({ status: 'loaded', value });
            })
            .catch((reason) => {
                if (!controller.signal.aborted) setSettings({ status: 'error', error: String(reason) });
            });
        return () => controller.abort();
    }, [projectId, retry]);
    if (settings.status === 'loading') return <Skeleton active paragraph={{ rows: 4 }} />;
    if (settings.status === 'error') {
        return <Alert type='error' showIcon message={translate('Không tải được cấu hình nhãn')}
            description={settings.error} action={<Button onClick={() => setRetry(retry + 1)}>{translate('Tải lại')}</Button>} />;
    }
    if (settings.value === null) {
        return <LabelsEditor labels={labels.map((label) => label.toJSON())} onSubmit={onSubmit} />;
    }
    return <LabelManager key={projectId} labels={labels} settings={settings.value} onSubmit={onSubmit} />;
}
