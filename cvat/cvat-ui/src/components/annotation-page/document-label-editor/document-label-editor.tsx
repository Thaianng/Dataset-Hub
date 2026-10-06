import React, { useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { Alert, Button, Empty, Input, Popconfirm, Segmented } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { CombinedState } from 'reducers';
import { getCore, ObjectState, ObjectType } from 'cvat-core-wrapper';
import { createAnnotationsAsync, updateAnnotationsAsync, removeObject } from 'actions/annotation-actions';
import { enableDocumentLabels } from 'components/dataset-hub/api/client';
import AnnotationContent, { hasAnnotationHtml } from 'components/common/annotation-content';
import './styles.scss';

type Kind = 'kie' | 'qa';
type Value = { kind: Kind; key: string; value: string };

function decode(content: string): Value {
    const value = JSON.parse(content);
    if (!value || !['kie', 'qa'].includes(value.kind) || typeof value.key !== 'string' ||
        typeof value.value !== 'string') throw new Error('Nội dung KIE/QA không hợp lệ. Kiểm tra thuộc tính content.');
    return value;
}

function ValueForm({ initial, disabled, onApply, onCancel }: {
    initial: Value; disabled: boolean; onApply(value: Value): Promise<void>; onCancel(): void;
}): JSX.Element {
    const [key, setKey] = useState(initial.key);
    const [value, setValue] = useState(initial.value);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const oversized = JSON.stringify({ kind: initial.kind, key: key.trim(), value }).length > 65535;
    const apply = async (): Promise<void> => {
        setBusy(true);
        setError('');
        try { await onApply({ kind: initial.kind, key: key.trim(), value }); }
        catch (reason) { setError(String(reason)); }
        finally { setBusy(false); }
    };
    return <div className='cvat-document-form'>
        <label>{initial.kind === 'qa' ? 'Câu hỏi' : 'Tên trường'}
            <Input.TextArea data-testid='document-key' value={key} maxLength={4096} autoSize={{ minRows: 1, maxRows: 4 }}
                disabled={disabled || busy} onChange={(event) => setKey(event.target.value)} />
        </label>
        <label>{initial.kind === 'qa' ? 'Câu trả lời' : 'Giá trị'}
            <Input.TextArea data-testid='document-value' value={value} maxLength={60000}
                autoSize={{ minRows: 2, maxRows: 8 }} disabled={disabled || busy} onChange={(event) => setValue(event.target.value)} />
        </label>
        {(error || oversized) && <Alert type='error' message={error || 'Nội dung vượt giới hạn 65.535 ký tự mã hóa của CVAT.'} />}
        <div className='cvat-document-form-actions'><Button disabled={busy} onClick={onCancel}>Hủy</Button>
        <Button data-testid='document-apply' disabled={disabled || !key.trim() || oversized} loading={busy}
            onClick={() => void apply()}>Áp dụng</Button></div>
    </div>;
}

function FieldCard({ state, disabled }: { state: ObjectState; disabled: boolean }): JSX.Element {
    const dispatch = useDispatch();
    const [editing, setEditing] = useState(false);
    const attribute = state.label.attributes.find((item) => item.name === 'content');
    let value: Value;
    try { value = decode(attribute ? state.attributes[attribute.id] : ''); }
    catch (error) { return <Alert type='error' message={String(error)} />; }
    return <article className='cvat-document-card' data-testid={`document-card-${state.clientID}`}>
        <div className='cvat-document-card-heading'><span>{value.kind.toUpperCase()} · Toàn trang</span>
            <Popconfirm title='Xóa mục này khỏi trang?' okButtonProps={{ id: 'document-delete-confirm' }} onConfirm={() => dispatch(removeObject(state, false))}>
                <Button size='small' type='text' danger icon={<DeleteOutlined />} aria-label='Xóa nhãn'
                    data-testid='document-delete' disabled={disabled || state.lock} />
            </Popconfirm>
        </div>
        {editing ? <ValueForm initial={value} disabled={disabled || state.lock} onCancel={() => setEditing(false)} onApply={async (next) => {
            if (!attribute) throw new Error('Nhãn thiếu thuộc tính content');
            state.attributes = { ...state.attributes, [attribute.id]: JSON.stringify(next) };
            await dispatch(updateAnnotationsAsync([state]));
            setEditing(false);
        }} /> : <>
            {hasAnnotationHtml(value.key) ? <details open className='cvat-annotation-html-preview' data-testid='document-html-preview'>
                <summary>{value.kind === 'qa' ? 'Câu hỏi' : 'Tên trường'}</summary>
                <AnnotationContent content={value.key} />
            </details> : <strong>{value.key}</strong>}
            {hasAnnotationHtml(value.value) ? <details open className='cvat-annotation-html-preview' data-testid='document-html-preview'>
                <summary>Xem nội dung</summary><AnnotationContent content={value.value} />
            </details> : <p className='cvat-document-value'>{value.value || '—'}</p>}
            <Button size='small' data-testid='document-edit' disabled={disabled || state.lock}
                onClick={() => setEditing(true)}>Chỉnh sửa</Button>
        </>}
    </article>;
}

export default function DocumentLabelEditor(): JSX.Element {
    const dispatch = useDispatch();
    const job = useSelector((state: CombinedState) => state.annotation.job.instance);
    const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
    const states: ObjectState[] = useSelector((state: CombinedState) => state.annotation.annotations.states);
    const labels = useSelector((state: CombinedState) => state.annotation.job.labels);
    const uploading = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading || !!state.annotation.historyPreview?.loading);
    const [selectedKind, setKind] = useState<Kind | null>(null);
    const [adding, setAdding] = useState(false);
    const [error, setError] = useState('');
    const [enabling, setEnabling] = useState(false);
    const fields = states.filter((item) => item.objectType === ObjectType.TAG && ['KIE', 'QA'].includes(item.label.name));
    const kind: Kind = selectedKind ?? (fields.some((item) => item.label.name === 'QA') &&
        !fields.some((item) => item.label.name === 'KIE') ? 'qa' : 'kie');
    const label = labels.find((item) => item.name === kind.toUpperCase());
    const attribute = label?.attributes.find((item) => item.name === 'content');
    const enable = async (): Promise<void> => {
        if (!job) return;
        setError('');
        if (job.annotations.hasUnsavedChanges()) { setError('Hãy Save trước khi bật KIE/QA cho project.'); return; }
        setEnabling(true);
        try { await enableDocumentLabels(job.taskId); window.location.reload(); }
        catch (reason) { setError(String(reason)); setEnabling(false); }
    };
    return <section className='cvat-document-editor' data-testid='document-label-editor'>
        <header><strong>Nội dung trang {frame + 1}</strong>
            <p>Trích xuất trường và hỏi đáp, không cần bbox. Áp dụng vào job rồi nhấn Save để đồng bộ.</p></header>
        {error && <Alert type='error' showIcon message={error} />}
        <Segmented value={kind} options={[{ label: <span data-testid='document-mode-kie'>KIE · Trường</span>, value: 'kie' }, { label: <span data-testid='document-mode-qa'>QA · Hỏi đáp</span>, value: 'qa' }]}
            onChange={(next) => { setKind(next as Kind); setAdding(false); }} />
        {!attribute ? <Alert type='info' message='Project chưa bật đầy đủ KIE/QA.' description={<>
            Người quản lý có thể bật để bổ sung nhãn; ảnh và nhãn hiện có được giữ nguyên.
            <Button data-testid='document-enable' loading={enabling} disabled={uploading}
                onClick={() => void enable()}>Bật KIE/QA</Button>
        </>} /> : <Button icon={<PlusOutlined />} data-testid='document-add' disabled={uploading}
            onClick={() => setAdding(true)}>Thêm {kind === 'kie' ? 'trường' : 'câu hỏi'}</Button>}
        {adding && label && attribute && <ValueForm key={`${frame}-${kind}`} initial={{ kind, key: '', value: '' }}
            disabled={uploading} onCancel={() => setAdding(false)} onApply={async (value) => {
                const state = new (getCore().classes.ObjectState)({ objectType: ObjectType.TAG,
                    label, frame, attributes: { [attribute.id]: JSON.stringify(value) } });
                await dispatch(createAnnotationsAsync([state]));
                setAdding(false);
            }} />}
        <div className='cvat-document-fields'>
            {fields.filter((item) => item.label.name === kind.toUpperCase()).map((item) =>
                <FieldCard key={`${frame}-${item.clientID}`} state={item} disabled={uploading} />)}
            {!fields.some((item) => item.label.name === kind.toUpperCase()) && !adding &&
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description='Chưa có mục nào trên trang này' />}
        </div>
    </section>;
}
