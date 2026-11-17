import { formatMessage, translate } from 'i18n';
import React, {
    useEffect, useLayoutEffect, useRef, useState,
} from 'react';
import { Alert, Button, Tooltip } from 'antd';
import { BoldOutlined, ItalicOutlined, UnderlineOutlined } from '@ant-design/icons';
import {
    annotationFragment, annotationHtml, annotationTextHtml, hasAnnotationHtml,
} from './annotation-html';
import './annotation-text-editor.scss';

type Command = 'bold' | 'italic' | 'underline';
const formats: { command: Command; label: string; key: string; icon: JSX.Element }[] = [
    {
        command: 'bold', label: translate('Đậm'), key: 'B', icon: <BoldOutlined />,
    },
    {
        command: 'italic', label: translate('Nghiêng'), key: 'I', icon: <ItalicOutlined />,
    },
    {
        command: 'underline', label: translate('Gạch chân'), key: 'U', icon: <UnderlineOutlined />,
    },
];

function editableSelection(container: HTMLElement): HTMLElement | null {
    const selection = window.getSelection();
    if (!selection?.rangeCount) return null;
    const range = selection.getRangeAt(0);
    const anchor = range.startContainer instanceof Element ? range.startContainer : range.startContainer.parentElement;
    const field = anchor?.closest<HTMLElement>('[contenteditable="true"]');
    return field && container.contains(field) && field.contains(range.endContainer) ? field : null;
}

function formatSelection(container: HTMLElement, command: Command): void {
    const field = editableSelection(container);
    const selection = window.getSelection();
    if (!field || !selection?.rangeCount) throw new Error(translate('Chọn nội dung trong ô đang sửa trước khi định dạng.'));
    const range = selection.getRangeAt(0).cloneRange();
    field.focus({ preventScroll: true });
    selection.removeAllRanges();
    selection.addRange(range);
    // Native editing commands preserve the browser undo history, including typing and formatting.
    document.execCommand('styleWithCSS', false, 'false');
    if (!document.execCommand(command, false)) throw new Error(formatMessage('Trình duyệt không thực hiện được định dạng {0}.', [String(command)]));
    field.dispatchEvent(new Event('input', { bubbles: true }));
}

export function AnnotationTextToolbar({ target, disabled }: {
    target: React.RefObject<HTMLElement>; disabled: boolean;
}): JSX.Element {
    const [active, setActive] = useState<Command[]>([]);
    const [available, setAvailable] = useState(false);
    const [error, setError] = useState('');
    useEffect(() => {
        const update = (): void => {
            const field = target.current && editableSelection(target.current);
            setAvailable(!!field);
            const next = field ? formats.filter(({ command }) => document.queryCommandState(command))
                .map(({ command }) => command) : [];
            setActive((previous) => (previous.length === next.length &&
                previous.every((command, index) => command === next[index]) ? previous : next));
        };
        document.addEventListener('selectionchange', update);
        return () => document.removeEventListener('selectionchange', update);
    }, [target]);
    return <>
        <div className='cvat-text-format-tools' role='group' aria-label={translate('Định dạng nội dung')}>
            {formats.map(({
                command, label, key, icon,
            }) => <Tooltip key={command} title={`${label} · Ctrl/⌘ + ${key}`}>
                <Button size='small' type='text' icon={icon} aria-label={label} aria-pressed={active.includes(command)}
                    data-testid={`annotation-format-${command}`} disabled={disabled || !available}
                    onKeyDown={(event) => event.stopPropagation()}
                    onMouseDown={(event) => event.preventDefault()} onClick={() => {
                        try {
                            if (!target.current) throw new Error(translate('Ô nội dung không còn hiển thị. Mở lại nhãn để sửa.'));
                            formatSelection(target.current, command); setError('');
                            setActive(formats.filter((entry) => document.queryCommandState(entry.command))
                                .map((entry) => entry.command));
                        } catch (reason) { if (!(reason instanceof Error)) throw reason; setError(reason.message); }
                    }} />
            </Tooltip>)}
        </div>
        {error && <Alert type='error' message={error} />}
    </>;
}

interface InputProps {
    value: string;
    disabled: boolean;
    label: string;
    testId: string;
    onChange(value: string): void;
}

export const AnnotationTextInput = React.forwardRef<HTMLDivElement, InputProps>(({
    value, disabled, label, testId, onChange,
}, forwardedRef): JSX.Element => {
    const ref = useRef<HTMLDivElement>(null);
    const emitted = useRef<string | null>(null);
    const composing = useRef(false);
    const [error, setError] = useState('');
    React.useImperativeHandle(forwardedRef, () => ref.current as HTMLDivElement);
    useLayoutEffect(() => {
        if (ref.current && value !== emitted.current) {
            ref.current.replaceChildren(annotationFragment(value));
            emitted.current = value;
        }
    }, [value]);
    const publish = (): void => {
        if (!ref.current || disabled || composing.current) return;
        const html = annotationHtml(ref.current.innerHTML).replace(/\n/g, '<br>');
        const text = ref.current.textContent || '';
        let next = html;
        if (!text && !ref.current.querySelector('table, hr')) next = '';
        else if (!hasAnnotationHtml(html)) next = hasAnnotationHtml(text) ? `<span>${html}</span>` : text;
        setError(Array.from(next).length > 65535 ? translate('Nội dung vượt giới hạn 65.535 ký tự của CVAT.') : '');
        if (next !== emitted.current) { emitted.current = next; onChange(next); }
    };
    const insert = (html: string): void => {
        try {
            const safeHtml = annotationHtml(html).replace(/\n/g, '<br>');
            if (!document.execCommand('insertHTML', false, safeHtml)) {
                throw new Error(translate('Trình duyệt không dán được nội dung vào ô đang sửa.'));
            }
            publish();
        } catch (reason) { if (!(reason instanceof Error)) throw reason; setError(reason.message); }
    };
    return <>
        <div ref={ref} role='textbox' aria-label={label} aria-multiline='true' aria-disabled={disabled}
            data-testid={testId} contentEditable={!disabled} suppressContentEditableWarning tabIndex={disabled ? -1 : 0}
            className='cvat-annotation-content cvat-text-editor-input' onInput={publish}
            onCompositionStart={() => { composing.current = true; }} onCompositionEnd={() => {
                composing.current = false; publish();
            }} onKeyDown={(event) => {
                event.stopPropagation();
                if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's' && !event.altKey) {
                    event.preventDefault();
                    setError(translate('Nhấn Áp dụng trước, rồi Save để lưu nhãn.'));
                    return;
                }
                const format = formats.find((entry) => entry.key.toLowerCase() === event.key.toLowerCase());
                if (format && (event.ctrlKey || event.metaKey) && !event.altKey && !disabled) {
                    event.preventDefault();
                    try { formatSelection(event.currentTarget, format.command); } catch (reason) {
                        if (!(reason instanceof Error)) throw reason; setError(reason.message);
                    }
                }
            }} onPaste={(event) => {
                event.preventDefault();
                if (!disabled) {
                    insert(event.clipboardData.getData('text/html') ||
                    annotationTextHtml(event.clipboardData.getData('text/plain')));
                }
            }} onDrop={(event) => {
                event.preventDefault();
                if (!disabled) setError(translate('Dùng Ctrl/⌘ + V để dán nội dung vào đúng vị trí con trỏ.'));
            }} />
        {error && <Alert type='error' message={error} />}
    </>;
});
AnnotationTextInput.displayName = 'AnnotationTextInput';

export default function AnnotationTextEditor(props: InputProps): JSX.Element {
    const ref = useRef<HTMLDivElement>(null);
    return <div className='cvat-text-editor'>
        <AnnotationTextToolbar target={ref} disabled={props.disabled} />
        <AnnotationTextInput ref={ref} {...props} />
    </div>;
}
