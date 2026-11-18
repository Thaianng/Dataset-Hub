import { translate } from 'i18n';
import React, { useState } from 'react';
import 'components/common/annotation-view-switch.scss';
import { useDispatch, useSelector } from 'react-redux';
import {
    Alert, Button, Empty, Popconfirm, Segmented,
} from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { CombinedState } from 'reducers';
import { getCore, ObjectState, ObjectType } from 'cvat-core-wrapper';
import { createAnnotationsAsync, updateAnnotationsAsync, removeObject } from 'actions/annotation-actions';
import { enableDocumentLabels } from 'components/dataset-hub/api/client';
import AnnotationContent, { hasAnnotationHtml } from 'components/common/annotation-content';
import AnnotationTextEditor from 'components/common/annotation-text-editor';
import { annotationFragment } from 'components/common/annotation-html';
import './styles.scss';

type Value = { kind: 'qa'; key: string; value: string };
type ContentView = 'rendered' | 'raw';

function decode(content: string): Value {
    const value: Value = JSON.parse(content);
    if (!value || value.kind !== 'qa' || typeof value.key !== 'string' ||
        typeof value.value !== 'string' || !value.key.trim()) {
        throw new Error(translate('Nội dung QA cần câu hỏi và câu trả lời hợp lệ. Kiểm tra thuộc tính content.'));
    }
    return value;
}

function ValueForm({
    initial, disabled, onApply, onCancel,
}: {
    initial: Value; disabled: boolean; onApply(value: Value): Promise<void>; onCancel(): void;
}): JSX.Element {
    const [key, setKey] = useState(initial.key);
    const [value, setValue] = useState(initial.value);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const oversized = JSON.stringify({ kind: 'qa', key: key.trim(), value }).length > 65535;
    const invalidQuestion = !annotationFragment(key).textContent?.trim() || key.length > 4096;
    const apply = async (): Promise<void> => {
        setBusy(true);
        setError('');
        try { await onApply({ kind: 'qa', key: key.trim(), value }); } catch (reason) { setError(String(reason)); } finally { setBusy(false); }
    };
    return <div className='cvat-document-form'>
        <span>{translate('Câu hỏi')}</span>
        <AnnotationTextEditor testId='document-key' label={translate('Câu hỏi')} value={key} disabled={disabled || busy}
            onChange={setKey} />
        <span>{translate('Câu trả lời')}</span>
        <AnnotationTextEditor testId='document-value' label={translate('Câu trả lời')} value={value} disabled={disabled || busy}
            onChange={setValue} />
        {(error || oversized) && <Alert type='error' message={error ||
             translate('Nội dung vượt giới hạn 65.535 ký tự mã hóa của CVAT.')} />}
        {key.length > 4096 && <Alert type='error' message={translate('Câu hỏi vượt giới hạn 4.096 ký tự.')} />}
        <div className='cvat-document-form-actions'>
            <Button disabled={busy} onClick={onCancel}>{translate('Hủy')}</Button>
            <Button data-testid='document-apply' disabled={disabled || invalidQuestion || oversized} loading={busy}
                onClick={() => { apply(); }}>{translate('Áp dụng')}</Button>
        </div>
    </div>;
}

function FieldCard({ state, disabled, view }: { state: ObjectState; disabled: boolean; view: ContentView }):
JSX.Element {
    const dispatch = useDispatch();
    const [editing, setEditing] = useState(false);
    const attribute = state.label.attributes.find((item) => item.name === 'content');
    let value: Value;
    try { value = decode(attribute ? state.attributes[attribute.id] : ''); } catch (error) {
        return <Alert type=
            'error' message={String(error)} />;
    }
    return <article className='cvat-document-card' data-testid={`document-card-${state.clientID}`}>
        <div className='cvat-document-card-heading'>
            <span className='cvat-document-card-badge'>{`${translate('QA ·')} `}{state.clientID}</span>
            <Popconfirm title={translate('Xóa câu hỏi này?')} okButtonProps={{ id: 'document-delete-confirm' }}
                onConfirm={() => dispatch(removeObject(state, false))}>
                <Button size='small' type='text' danger icon={<DeleteOutlined />} aria-label={translate('Xóa câu hỏi')}
                    data-testid='document-delete' disabled={disabled || state.lock} />
            </Popconfirm>
        </div>
        {editing ? <ValueForm initial={value} disabled={disabled || state.lock} onCancel={() => setEditing(false)}
            onApply={async (next) => {
                if (!attribute) throw new Error(translate('Nhãn QA thiếu thuộc tính content'));
                // CVAT requires this setter to record attribute update flags before saving.
                // eslint-disable-next-line no-param-reassign
                state.attributes = { ...state.attributes, [attribute.id]: JSON.stringify(next) };
                await dispatch(updateAnnotationsAsync([state]));
                setEditing(false);
            }} /> : <>
            {view === 'raw' ? <pre className='cvat-document-raw' data-testid='document-raw'>{JSON.stringify(value,
                null,
                2)}</pre> : <>
                {hasAnnotationHtml(value.key) ? <details open className='cvat-annotation-html-preview' data-testid=
                    'document-html-preview'>
                    <summary>{translate('Câu hỏi')}</summary><AnnotationContent content={value.key} />
                </details> : <strong>{value.key}</strong>}
                {hasAnnotationHtml(value.value) ? <details open className='cvat-annotation-html-preview'
                    data-testid='document-html-preview'>
                    <summary>{translate('Câu trả lời')}</summary><AnnotationContent content={value.value} />
                </details> : <p className='cvat-document-value'>{value.value || '—'}</p>}
            </>}
            <Button size='small' data-testid='document-edit' disabled={disabled || state.lock}
                onClick={() => setEditing(true)}>{translate('Chỉnh sửa')}</Button>
        </>}
    </article>;
}

export default function DocumentLabelEditor(): JSX.Element {
    const dispatch = useDispatch();
    const job = useSelector((state: CombinedState) => state.annotation.job.instance);
    const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
    const states: ObjectState[] = useSelector((state: CombinedState) => state.annotation.annotations.states);
    const labels = useSelector((state: CombinedState) => state.annotation.job.labels);
    const uploading = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading ||
         !!state.annotation.historyPreview);
    const [adding, setAdding] = useState(false);
    const [error, setError] = useState('');
    const [enabling, setEnabling] = useState(false);
    const [view, setView] = useState<ContentView>('rendered');
    const fields = states.filter((item) => item.objectType === ObjectType.TAG && item.label.name === 'QA');
    const label = labels.find((item) => item.name === 'QA');
    const attribute = label?.attributes.find((item) => item.name === 'content');
    const enable = async (): Promise<void> => {
        if (!job) return;
        setError('');
        if (job.annotations.hasUnsavedChanges()) { setError(translate('Hãy Save trước khi bật QA cho project.')); return; }
        setEnabling(true);
        try { await enableDocumentLabels(job.taskId); window.location.reload(); } catch (reason) {
            setError(String(reason)); setEnabling(false);
        }
    };
    return <section className='cvat-document-editor' data-testid='document-label-editor'>
        {error && <Alert type='error' showIcon message={error} />}
        <div className='cvat-document-toolbar'>
            {fields.length > 0 && <Segmented className='cvat-annotation-view-switch' size='small' value={view}
                aria-label={translate('Cách hiển thị câu hỏi')}
                options={[
                    { value: 'rendered', label: <span data-testid='document-view-rendered'>{translate('Hiển thị')}</span> },
                    { value: 'raw', label: <span data-testid='document-view-raw'>{translate('Raw')}</span> },
                ]} onChange={(value) => setView(value as ContentView)} />}
            {!attribute ? <Button data-testid='document-enable' loading={enabling} disabled={uploading}
                onClick={() => { enable(); }}>{translate('Bật QA')}</Button> :
                <Button icon={<PlusOutlined />} data-testid='document-add' disabled={uploading}
                    onClick={() => setAdding(true)}>{translate('Thêm câu hỏi')}</Button>}
        </div>
        {adding && label && attribute && <ValueForm key={frame} initial={{ kind: 'qa', key: '', value: '' }}
            disabled={uploading} onCancel={() => setAdding(false)} onApply={async (value) => {
                const state = new (getCore().classes.ObjectState)({
                    objectType: ObjectType.TAG,
                    label,
                    frame,
                    attributes: { [attribute.id]: JSON.stringify(value) },
                });
                await dispatch(createAnnotationsAsync([state]));
                setAdding(false);
            }} />}
        <div className='cvat-document-fields'>
            {fields.map((item) => <FieldCard key={`${frame}-${item.clientID}`} state={item} disabled={uploading}
                view={view} />)}
            {!fields.length && !adding && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description=
                {translate('Chưa có câu hỏi trên ảnh này')} />}
        </div>
    </section>;
}
