// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import React, { useMemo, useRef, useState } from 'react';
import { useSelector } from 'react-redux';
import { CombinedState } from 'reducers';
import { ObjectState } from 'cvat-core-wrapper';
import {
    Alert, Button, Checkbox, Dropdown, Modal, Select, Tooltip,
} from 'antd';
import {
    TableOutlined, PlusOutlined, DeleteOutlined, MergeCellsOutlined, SplitCellsOutlined, UndoOutlined,
} from '@ant-design/icons';
import { AnnotationTextInput, AnnotationTextToolbar } from 'components/common/annotation-text-editor';
import { annotationHtml, annotationTextHtml, hasAnnotationHtml } from 'components/common/annotation-html';
import {
    firstEditableTable, readTables, updateTableCells, validateTableAttribute,
} from './table-model';
import {
    tableGrid, repairTableSpans, rectangularSelection, insertTableRow, deleteTableRow, insertTableColumn,
    deleteTableColumn, mergeTableCells, splitTableCell,
} from './table-grid';
import TableReferenceImage from './table-reference-image';
import './styles.scss';

interface Props {
    clientID: number;
    attributeName: string;
    value: string;
    disabled: boolean;
    onChange(value: string): void;
}
interface Draft { html: string; changes: Record<number, string> }

export default function TableAttributeEditor({
    clientID, attributeName, value, disabled, onChange,
}: Props): JSX.Element | null {
    const labelName = useSelector((state: CombinedState) => (state.annotation.annotations.states as ObjectState[])
        .flatMap((entry) => [entry, ...entry.elements]).find((entry) => entry.clientID === clientID)?.label.name);
    const [source, setSource] = useState<string | null>(null);
    const [draft, setDraft] = useState<Draft>({ html: '', changes: {} });
    const [past, setPast] = useState<Draft[]>([]);
    const [tableIndex, setTableIndex] = useState(0);
    const [selection, setSelection] = useState<number[]>([]);
    const [selecting, setSelecting] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [repaired, setRepaired] = useState({ trimmed: 0, padded: 0 });
    const editor = useRef<HTMLDivElement>(null);
    const trigger = useRef<HTMLButtonElement>(null);
    const parsed = useMemo(() => {
        if (!draft.html) return { tables: [], grid: null, problem: null };
        let tables: ReturnType<typeof readTables> = [];
        try {
            tables = readTables(draft.html);
            return { tables, grid: tableGrid(draft.html, tableIndex), problem: null };
        } catch (reason) {
            if (!(reason instanceof Error)) throw reason;
            // Keep the table list so the picker still offers the inner tables of a nested layout.
            return { tables, grid: null, problem: reason.message };
        }
    }, [draft.html, tableIndex]);
    const hasTable = /<table[\s>]/i.test(value);
    const tableLabel = ['table', 'bảng', 'bang'].includes(labelName?.split('/').pop()?.trim().toLowerCase() || '');
    if (!hasTable && !(tableLabel && attributeName === 'content')) return null;
    const stale = source !== null && source !== value;
    const locked = disabled || stale;
    const active = parsed.grid?.cells.find((cell) => cell.index === selection[0]);
    const table = parsed.tables[tableIndex];
    const editableTables = parsed.tables.map((entry, index) => ({ entry, index })).filter(({ entry }) => !entry.nested);
    const hasNested = parsed.tables.some((entry) => entry.nested);
    const columnWidths = Array.from({ length: parsed.grid?.columns || 0 }, () => 6);
    const textByIndex = new Map<number, string>(table?.rows.flat().map((cell): [number, string] => [cell.index,
        cell.text]) || []);
    parsed.grid?.cells.forEach((cell) => {
        if (cell.width === 1) {
            columnWidths[cell.column] = Math.max(columnWidths[cell.column],
                Math.min(48, Array.from(textByIndex.get(cell.index) || '').length));
        }
    });
    const totalWidth = columnWidths.reduce((sum, width) => sum + width, 0);

    const open = (): void => {
        const fixed = hasTable ? repairTableSpans(value) : {
            html: '', trimmed: 0, padded: 0,
        };
        const html = hasTable ? fixed.html : `<table><tbody><tr><td>${hasAnnotationHtml(value) ? annotationHtml(value) :
            annotationTextHtml(value)}</td><td></td></tr><tr><td></td><td></td></tr></tbody></table>`;
        setSource(value); setDraft({ html, changes: {} }); setPast([]);
        let first = 0;
        try {
            first = firstEditableTable(readTables(html));
        } catch (reason) {
            if (!(reason instanceof Error)) throw reason;
        }
        setTableIndex(first); setSelection([]); setSelecting(false); setError(null);
        setRepaired({ trimmed: fixed.trimmed, padded: fixed.padded });
    };
    const close = (): void => {
        setSource(null);
        requestAnimationFrame(() => trigger.current?.focus({ preventScroll: true }));
    };
    const apply = (): void => {
        if (source === null || locked) return;
        try {
            onChange(validateTableAttribute(updateTableCells(draft.html, draft.changes))); close();
        } catch (reason) { if (!(reason instanceof Error)) throw reason; setError(reason.message); }
    };
    const transform = (operation: (html: string) => string): void => {
        if (locked) return;
        try {
            const html = operation(updateTableCells(draft.html, draft.changes));
            setPast([...past.slice(-49), draft]); setDraft({ html, changes: {} });
            setSelection([]); setError(null);
        } catch (reason) { if (!(reason instanceof Error)) throw reason; setError(reason.message); }
    };
    const choose = (index: number, event: React.MouseEvent): void => {
        if (event.shiftKey && selection.length && parsed.grid) {
            event.preventDefault(); setSelection(rectangularSelection(parsed.grid, selection[0], index));
        } else if (selecting || event.ctrlKey || event.metaKey) {
            event.preventDefault();
            setSelection(selection.includes(index) ? selection.filter((entry) => entry !== index) : [...selection,
                index]);
        } else setSelection([index]);
    };
    const insertItems = active ? [
        {
            key: 'row-before',
            label: <span data-testid='table-row-before'>{translate('Hàng phía trên')}</span>,
            onClick: () => transform((html) => insertTableRow(html, tableIndex, active.row)),
        },
        {
            key: 'row-after',
            label: <span data-testid='table-row-after'>{translate('Hàng phía dưới')}</span>,
            onClick: () => transform((html) => insertTableRow(html, tableIndex, active.row + active.height)),
        },
        {
            key: 'column-before',
            label: <span data-testid='table-column-before'>{translate('Cột bên trái')}</span>,
            onClick: () => transform((html) => insertTableColumn(html, tableIndex, active.column)),
        },
        {
            key: 'column-after',
            label: <span data-testid='table-column-after'>{translate('Cột bên phải')}</span>,
            onClick: () => transform((html) => insertTableColumn(html, tableIndex, active.column + active.width)),
        },
    ] : [];
    const deleteItems = active ? [
        {
            key: 'contents',
            label: <span data-testid='table-clear-cells'>{translate('Xóa nội dung ô đã chọn')}</span>,
            onClick:
             () => transform((html) => updateTableCells(html, Object.fromEntries(selection.map((index) => [index,
                 ''])))),
        },
        {
            key: 'row',
            label: <span data-testid='table-delete-row'>{translate('Xóa hàng hiện tại')}</span>,
            onClick: () => transform((html) => deleteTableRow(html, tableIndex, active.row)),
        },
        {
            key: 'column',
            label: <span data-testid='table-delete-column'>{translate('Xóa cột hiện tại')}</span>,
            onClick: () => transform((html) => deleteTableColumn(html, tableIndex, active.column)),
        },
    ] : [];

    return <>
        <Button ref={trigger} size='small' icon={<TableOutlined />} disabled={disabled} onClick={open}
            data-testid='cvat-table-edit-open'>{hasTable ? translate('Sửa bảng') : translate('Tạo bảng')}</Button>
        {/* Keep hit targets stable during rapid edits and release the portal immediately on close. */}
        {source !== null && <Modal open title={translate('Chỉnh sửa bảng')} width='96vw' style={{ top: 20 }}
            transitionName='' maskTransitionName=''
            className='cvat-table-editor' onCancel={close} maskClosable={false}
            footer={<div className='cvat-table-editor-footer'><span>{translate('Áp dụng rồi nhấn Save của CVAT để lưu nhãn.')}</
                span><div>
                <Button data-testid='cvat-table-edit-cancel' onClick={close}>{translate('Hủy')}</Button>
                <Button type='primary' data-testid='cvat-table-edit-apply' disabled={locked || !table}
                    onClick={apply}>{translate('Áp dụng')}</Button>
            </div></div>}>
            {error && <Alert type='error' showIcon message={error} />}
            {parsed.problem && <Alert type='error' showIcon message={parsed.problem} />}
            {hasNested && <Alert
                type='info'
                showIcon
                data-testid='table-nested-info'
                message={translate('Bảng này có bảng con. Chọn từng bảng con trong danh sách để sửa ô; muốn đổi cấu trúc bảng ngoài thì sửa HTML ở chế độ Raw.')}
            />}
            {(repaired.trimmed > 0 || repaired.padded > 0) && (
                <Alert
                    type='info'
                    showIcon
                    data-testid='table-spans-repaired'
                    message={formatMessage(
                        'HTML gốc lệch cấu trúc nên đã tự chỉnh: cắt {0} ô gộp vượt cuối bảng, thêm {1} ô trống vào hàng thiếu ô. Nội dung không đổi. Nhấn Áp dụng để lưu bản đã chỉnh.',
                        [String(repaired.trimmed), String(repaired.padded)],
                    )}
                />
            )}
            {stale && <Alert type='error' showIcon message=
                {translate('Nhãn đã thay đổi. Đóng và mở lại để sửa nội dung mới nhất.')} />}
            <div className='cvat-table-editor-layout'>
                <TableReferenceImage clientID={clientID} />
                <section className='cvat-table-editor-data' aria-label={translate('Bảng chỉnh sửa')}>
                    <div className='cvat-table-pane-heading'><strong>{translate('Bảng chỉnh sửa')}</strong>
                        {editableTables.length > 1 && <Select aria-label={translate('Chọn bảng')} value={tableIndex}
                            options={editableTables.map(({ entry, index }, position) => ({
                                value: index,
                                label: entry.caption ||
                                 formatMessage('Bảng {0}', [String(position + 1)]),
                            }))}
                            onChange={(index) => { setTableIndex(index); setSelection([]); }} />}
                        <span>{parsed.grid?.rows || 0}{` ${translate('hàng ·')} `}{parsed.grid?.columns || 0}{` ${translate('cột')}`}</span>
                    </div>
                    <div className='cvat-table-editor-tools'>
                        <AnnotationTextToolbar target={editor} disabled={locked || selecting} />
                        <Dropdown trigger={['click']} menu={{ items: insertItems }} disabled={locked || !active}>
                            <Button icon={<PlusOutlined />} disabled={locked || !active} data-testid=
                                'table-insert'>{translate('Chèn')}</Button>
                        </Dropdown>
                        <Button icon={<MergeCellsOutlined />} disabled={locked || selection.length < 2}
                            data-testid='table-merge' onClick={() => transform((html) => mergeTableCells(html,
                                tableIndex,
                                selection))}>{translate('Gộp ô')}</Button>
                        <Button icon={<SplitCellsOutlined />} disabled={locked || selection.length !== 1 ||
                             !active || active.width * active.height === 1}
                        data-testid='table-split' onClick={() => transform((html) => splitTableCell(html,
                            tableIndex,
                            selection[0]))}>{translate('Tách ô')}</Button>
                        <Dropdown trigger={['click']} menu={{ items: deleteItems }} disabled={locked || !active}>
                            <Button icon={<DeleteOutlined />} disabled={locked || !active} data-testid=
                                'table-delete'>{translate('Xóa')}</Button>
                        </Dropdown>
                        <Tooltip title={translate('Hoàn tác thay đổi gần nhất')}>
                            <Button aria-label={translate('Hoàn tác thay đổi')} icon={<UndoOutlined />} disabled={locked ||
                                 !past.length}
                            data-testid='table-undo' onClick={() => {
                                setDraft(past[past.length - 1]); setPast(past.slice(0, -1)); setSelection([]);
                                setError(null);
                            }} />
                        </Tooltip>
                    </div>
                    <div className='cvat-table-selection-bar'>
                        <Checkbox checked={selecting} onChange={(event) => setSelecting(event.target.checked)}
                            data-testid='table-multi-select'>{translate('Chọn nhiều ô')}</Checkbox>
                        <span>{selection.length ? formatMessage('{0} ô được chọn', [String(selection.length)]) :
                            translate('Chọn ô để sửa · Shift + bấm để chọn vùng')}</span>
                    </div>
                    <div ref={editor} className='cvat-table-editor-scroll'>
                        {table && <table data-testid={`cvat-table-editor-table-${tableIndex}`} style={{
                            minWidth:
                             columnWidths.length * 72,
                        }}>
                            {table.caption && <caption>{table.caption}</caption>}
                            <colgroup>{columnWidths.map((width, index) => <col key={index} style={{
                                width:
                                 `${(width / totalWidth) * 100}%`,
                            }} />)}</colgroup>
                            <tbody>{table.rows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell) => {
                                const Cell = cell.header ? 'th' : 'td';
                                return <Cell key={cell.index} rowSpan={cell.rowSpan} colSpan={cell.colSpan}
                                    className={selection.includes(cell.index) ? 'is-selected' : ''}
                                    tabIndex={selecting ? 0 : undefined}
                                    onMouseDown={(event) => choose(cell.index, event)}
                                    onFocus={() => {
                                        if (!selection.includes(cell.index)) setSelection([cell.index]);
                                    }} onKeyDown={(event) => {
                                        event.stopPropagation();
                                        if (selecting && event.key === ' ') {
                                            event.preventDefault();
                                            setSelection(selection.includes(cell.index) ?
                                                selection.filter((index) => index !== cell.index) :
                                                [...selection, cell.index]);
                                        }
                                    }}>
                                    <AnnotationTextInput
                                        label={formatMessage('Bảng {0}, hàng {1}, ô {2}', [String(tableIndex + 1), String(rowIndex + 1), String(cell.index + 1)])}
                                        testId={`cvat-table-editor-cell-${cell.index}`} disabled={locked || selecting}
                                        value={draft.changes[cell.index] ?? `<span>${cell.html}</span>`}
                                        onChange={(html) => {
                                            setPast([...past.slice(-49), draft]); setDraft({
                                                ...draft,
                                                changes: {
                                                    ...draft.changes,
                                                    [cell.index]:
                                             html,
                                                },
                                            }); setError(null);
                                        }} />
                                </Cell>;
                            })}</tr>)}</tbody>
                        </table>}
                    </div>
                </section>
            </div>
        </Modal>}
    </>;
}
