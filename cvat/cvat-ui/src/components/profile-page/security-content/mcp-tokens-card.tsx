// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import React, { useCallback, useEffect, useState } from 'react';
import {
    Alert, Button, Card, Input, List, Popconfirm, Space, Typography, message,
} from 'antd';
import {
    McpTokenCreated, McpTokenList, createMcpToken, getMcpTokens, revokeMcpToken,
} from 'components/dataset-hub/api/client';

const when = (value: string): string => new Date(value).toLocaleString('vi-VN');

function McpTokensCard(): JSX.Element | null {
    const [state, setState] = useState<McpTokenList | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [label, setLabel] = useState('');
    const [busy, setBusy] = useState(false);
    const [created, setCreated] = useState<McpTokenCreated | null>(null);

    const load = useCallback((signal?: AbortSignal) => {
        getMcpTokens(signal).then((value) => { setState(value); setError(null); })
            .catch((reason: Error) => { if (!signal?.aborted) setError(reason.message); });
    }, []);
    useEffect(() => {
        const controller = new AbortController();
        load(controller.signal);
        return () => controller.abort();
    }, [load]);

    if (state !== null && !state.eligible) return null;
    // Browser calls reach the Hub over an in-process bridge, so the mcp_url it returns names an internal host.
    const mcpUrl = `${window.location.origin}/v1/mcp`;
    const command = created ? 'claude mcp add --scope user --transport http dataset-hub ' +
        `${mcpUrl} --header "X-API-Key: ${created.token}"` : '';
    // Claude Desktop takes no headers for remote servers; mcp-remote bridges them. No space after the colon:
    // on Windows a space splits the argument and the header is lost.
    const desktopConfig = created ? JSON.stringify({
        mcpServers: {
            'dataset-hub': {
                command: 'npx',
                args: ['-y', 'mcp-remote', mcpUrl, '--header', `X-API-Key:${created.token}`],
            },
        },
    }, null, 2) : '';
    // `codex mcp add` can only send the token as a bearer token, which the Hub does not read.
    const codexConfig = created ? [
        '[mcp_servers.dataset-hub]',
        `url = "${mcpUrl}"`,
        `http_headers = { "X-API-Key" = "${created.token}" }`,
    ].join('\n') : '';
    return (
        <Card title={translate('Token MCP tạm thời')} data-testid='profile-mcp-tokens'>
            <Typography.Paragraph>
                {formatMessage('Kết nối Claude hoặc Codex với Dataset Hub để xem, review và gán nhãn job. Token chỉ mở được MCP, hết hạn sau {0} ngày và dùng đúng quyền của bạn.', [String(state?.lifetime_days ?? 7)])}
            </Typography.Paragraph>
            {error && <Alert type='error' showIcon message={error} />}
            {created && (
                <Alert
                    type='success'
                    showIcon
                    data-testid='profile-mcp-token-created'
                    message={translate('Token chỉ hiện một lần. Chạy lệnh này trong terminal để thêm vào Claude Code:')}
                    description={(
                        <Space direction='vertical' style={{ width: '100%' }}>
                            <Typography.Paragraph code copyable={{ text: command }} style={{ wordBreak: 'break-all', margin: 0 }}>
                                {command}
                            </Typography.Paragraph>
                            <Typography.Text type='secondary'>
                                {translate('Sau đó mở phiên Claude Code mới và chạy "claude mcp list": dòng dataset-hub phải báo Connected.')}
                            </Typography.Text>
                            <details data-testid='profile-mcp-token-desktop'>
                                <summary>{translate('Dùng app Claude Desktop thay cho Claude Code?')}</summary>
                                <Typography.Paragraph type='secondary' style={{ margin: '8px 0' }}>
                                    {translate('Cần cài Node.js. Trong Claude Desktop mở Settings → Developer → Edit Config, dán nội dung này vào file claude_desktop_config.json (gộp vào mcpServers nếu đã có), rồi thoát hẳn và mở lại app. claude.ai bản web chưa dùng được.')}
                                </Typography.Paragraph>
                                <Typography.Paragraph copyable={{ text: desktopConfig }} style={{ margin: 0 }}>
                                    <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all', margin: 0 }}>{desktopConfig}</pre>
                                </Typography.Paragraph>
                            </details>
                            <details data-testid='profile-mcp-token-codex'>
                                <summary>{translate('Dùng Codex?')}</summary>
                                <Typography.Paragraph type='secondary' style={{ margin: '8px 0' }}>
                                    {translate('Mở file ~/.codex/config.toml (Windows: %USERPROFILE%\\.codex\\config.toml, chưa có thì tạo mới), dán đoạn này vào cuối file rồi lưu. Nếu file đã có đoạn [mcp_servers.dataset-hub] cũ thì thay đoạn đó, đừng để hai đoạn trùng tên. Mở phiên Codex mới và gõ /mcp: phải thấy dataset-hub. Không dùng "codex mcp add" vì lệnh đó không gửi được token của Hub.')}
                                </Typography.Paragraph>
                                <Typography.Paragraph copyable={{ text: codexConfig }} style={{ margin: 0 }}>
                                    <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all', margin: 0 }}>{codexConfig}</pre>
                                </Typography.Paragraph>
                            </details>
                            <Typography.Text type='secondary'>
                                {formatMessage('Hết hạn lúc {0}. Không gửi token cho người khác.', [when(created.expires_at)])}
                            </Typography.Text>
                        </Space>
                    )}
                    closable
                    onClose={() => setCreated(null)}
                />
            )}
            <Space.Compact style={{ width: '100%', maxWidth: 520, margin: '12px 0' }}>
                <Input
                    value={label}
                    maxLength={100}
                    onChange={(event) => setLabel(event.target.value)}
                    placeholder={translate('Tên gợi nhớ, ví dụ: Laptop công ty')}
                    aria-label={translate('Tên token')}
                />
                <Button
                    type='primary'
                    loading={busy}
                    data-testid='profile-mcp-token-create'
                    disabled={state !== null && state.tokens.length >= state.max_active}
                    onClick={() => {
                        setBusy(true);
                        createMcpToken(label.trim())
                            .then((value) => { setCreated(value); setLabel(''); load(); })
                            .catch((reason: Error) => message.error(reason.message))
                            .finally(() => setBusy(false));
                    }}
                >
                    {translate('Tạo token')}
                </Button>
            </Space.Compact>
            <List
                size='small'
                locale={{ emptyText: translate('Chưa có token nào đang dùng') }}
                dataSource={state?.tokens ?? []}
                renderItem={(token) => (
                    <List.Item actions={[
                        <Popconfirm
                            key='revoke'
                            title={translate('Thu hồi token này? Ứng dụng AI dùng token này sẽ mất kết nối ngay.')}
                            okText={translate('Thu hồi')}
                            cancelText={translate('Huỷ')}
                            onConfirm={() => revokeMcpToken(token.token_id).then(() => load())
                                .catch((reason: Error) => message.error(reason.message))}
                        >
                            <Button danger size='small'>{translate('Thu hồi')}</Button>
                        </Popconfirm>,
                    ]}
                    >
                        <List.Item.Meta
                            title={token.label || translate('Không tên')}
                            description={formatMessage('Tạo {0} · hết hạn {1} · {2}', [when(token.created_at), when(token.expires_at),
                                token.last_used_at ? formatMessage('dùng lần cuối {0}', [when(token.last_used_at)]) :
                                    translate('chưa dùng')])}
                        />
                    </List.Item>
                )}
            />
        </Card>
    );
}

export default React.memo(McpTokensCard);
