// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import React, { useMemo, useState } from 'react';
import { Input, Select } from 'antd';
import { Label, LabelType, SerializedLabel } from 'cvat-core-wrapper';
import LabelForm from 'components/labels-editor/label-form';
import ConstructorUpdater from 'components/labels-editor/constructor-updater';
import { transformLabel } from 'components/labels-editor/labels-editor';
import { AnnotationTask, annotationTaskNames } from 'utils/annotation-task';
import config from 'config';

export type LabelTask = Exclude<AnnotationTask, 'all'>;
export interface LabelDraft { task: LabelTask; label: Label | null }

const geometry: Record<'detection' | 'segmentation', LabelType[]> = {
    detection: [LabelType.RECTANGLE, LabelType.ELLIPSE, LabelType.POLYLINE, LabelType.POINTS],
    segmentation: [LabelType.POLYGON, LabelType.MASK],
};

function newLabelType(task: LabelTask): LabelType {
    if (task === 'kie') return LabelType.ANY;
    if (['ocr', 'qa', 'classification'].includes(task)) return LabelType.TAG;
    return task === 'segmentation' ? LabelType.POLYGON : LabelType.RECTANGLE;
}

function managedAttributes(task: LabelTask): string[] {
    if (task === 'kie') return ['kie_key', 'content'];
    return ['ocr', 'qa'].includes(task) ? ['content'] : [];
}

function labelDefinition(draft: LabelDraft, values: SerializedLabel, key: string, labels: Label[]): SerializedLabel {
    const name = values.name.trim();
    if (!name || name.length > 64) throw new Error(translate('Tên nhãn cần từ 1 đến 64 ký tự.'));
    if (labels.some((label) => label.id !== draft.label?.id && label.name === name)) {
        throw new Error(formatMessage('Tên nhãn “{0}” đã tồn tại. Chọn tên hiển thị khác.', [String(name)]));
    }
    const reserved = ['qa', 'ocr'].includes(draft.task) ? draft.task.toUpperCase() : null;
    if ((reserved && name !== reserved) || (!reserved && ['KIE', 'QA', 'OCR'].includes(name))) {
        throw new Error(translate('KIE, QA và OCR là tên dành riêng. Đặt tên cụ thể cho lớp nhãn hoặc trường dữ liệu.'));
    }
    const original = draft.label?.toJSON();
    const managed = managedAttributes(draft.task);
    if (draft.task !== 'kie' && values.attributes.some((attr) => attr.name === 'kie_key')) {
        throw new Error(translate('Thuộc tính kie_key chỉ dành cho KIE. Chọn tác vụ KIE để tạo trường dữ liệu.'));
    }
    if (values.attributes.some((attr) => managed.includes(attr.name))) {
        throw new Error(formatMessage('Các thuộc tính {0} do Hub quản lý. Chọn tên khác cho thuộc tính tùy chỉnh.', [String(managed.join(', '))]));
    }
    const text = {
        mutable: true, input_type: 'text' as const, default_value: '', values: [],
    };
    let attributes = original?.attributes.filter((attr) => managed.includes(attr.name)) ?? [];
    if (draft.task === 'kie' && !original) {
        const fieldKey = key.trim();
        if (!fieldKey || fieldKey.length > 4096) throw new Error(translate('Khóa trường KIE cần từ 1 đến 4.096 ký tự.'));
        if (labels.some((label) => label.attributes.some((attr) => (
            attr.name === 'kie_key' && attr.defaultValue === fieldKey
        )))) throw new Error(formatMessage('Khóa trường KIE “{0}” đã tồn tại. Sửa trường hiện có thay vì tạo trùng.', [String(fieldKey)]));
        attributes = [
            {
                ...text, name: 'kie_key', mutable: false, default_value: fieldKey,
            },
            { ...text, name: 'content' },
        ];
    }
    if (!original && reserved) attributes = [{ ...text, name: 'content' }];
    const type = original?.type ?? newLabelType(draft.task);
    return transformLabel({
        ...original,
        ...values,
        id: original?.id,
        name,
        type: !original && ['detection', 'segmentation'].includes(draft.task) ? values.type : type,
        attributes: [...attributes, ...values.attributes],
    }, original ? [original] : []);
}

export default function TaskLabelForm({
    draft, labels, tasks, saving, onTask, onSave, onCancel,
}: {
    draft: LabelDraft; labels: Label[]; tasks: LabelTask[]; saving: boolean;
    onTask(task: LabelTask): void; onSave(label: SerializedLabel): Promise<void>; onCancel(): void;
}): JSX.Element {
    const [key, setKey] = useState(draft.label?.attributes.find((attr) => attr.name === 'kie_key')?.defaultValue ?? '');
    const initialLabel = useMemo<SerializedLabel>(() => {
        const original = draft.label?.toJSON();
        const managed = managedAttributes(draft.task);
        return {
            ...original,
            name: original?.name ?? (['qa', 'ocr'].includes(draft.task) ? draft.task.toUpperCase() : ''),
            type: original?.type ?? newLabelType(draft.task),
            color: original?.color ?? config.NEW_LABEL_COLOR,
            attributes: original?.attributes.filter((attr) => !managed.includes(attr.name)) ?? [],
        };
    }, [draft]);
    const submit = async (values: SerializedLabel): Promise<void> => {
        await onSave(labelDefinition(draft, values, key, labels));
    };
    const nativeProps = { label: initialLabel, labelNames: labels.map((label) => label.name), onCancel };
    return <section className='cvat-task-label-form' data-testid='task-label-form' aria-label={translate('Thiết lập nhãn')}>
        <div className='cvat-task-label-context'>
            <div><span id='task-label-task-caption'>{translate('Tác vụ')}</span>
                <Select<LabelTask> id='task-label-task' value={draft.task} disabled={saving || !!draft.label}
                    data-testid='task-label-task' aria-labelledby='task-label-task-caption' onChange={onTask}
                    options={tasks.map((task) => ({ value: task, label: annotationTaskNames[task] }))} />
            </div>
            {draft.task === 'kie' && <div><span id='task-label-key-caption'>{translate('Khóa trường KIE')}</span>
                <Input id='task-label-key' data-testid='task-label-key' value={key} maxLength={4096}
                    aria-labelledby='task-label-key-caption' disabled={saving} readOnly={!!draft.label} onChange={(event) => setKey(event.target.value)}
                    placeholder={translate('Ví dụ: thong_tin_giay_to.ngay_cap')} />
            </div>}
        </div>
        {initialLabel.type === LabelType.SKELETON ? <ConstructorUpdater {...nativeProps} onUpdate={submit} /> :
            <LabelForm {...nativeProps} onSubmit={submit}
                labelTypes={draft.task === 'detection' || draft.task === 'segmentation' ? geometry[draft.task] : undefined}
                showLabelType={!draft.label && ['detection', 'segmentation'].includes(draft.task)} />}
    </section>;
}
