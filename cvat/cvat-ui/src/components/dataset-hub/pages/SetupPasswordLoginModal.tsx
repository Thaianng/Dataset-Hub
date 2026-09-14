import { useState } from "react";
import { Alert, Button, Form, Input, Modal, Typography } from "antd";
import { setupPasswordLogin } from "../api/client";
import type { AdminUserResponse } from "../api/types";

export default function SetupPasswordLoginModal({ user, onClose, onSaved }: {
  user: AdminUserResponse;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(values: { username: string; password: string; email: string }): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await setupPasswordLogin(user.user_id, values);
      onSaved();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  return <Modal open title={`Thiết lập Viettel SSO: ${user.display_name}`} footer={null}
    closable={!busy} maskClosable={!busy} keyboard={!busy} onCancel={onClose}>
    <Typography.Paragraph>Tạo danh tính Viettel SSO cho tài khoản hiện có. Mật khẩu dùng được ngay và không phải đổi ở lần đăng nhập đầu. API key, dataset và quyền truy cập được giữ nguyên.</Typography.Paragraph>
    {error && <Alert type="error" showIcon message={error} />}
    <Form layout="vertical" initialValues={{ username: user.display_name, email: "" }} onFinish={save}>
      <Form.Item name="username" label="Tên đăng nhập" rules={[{ required: true }]}>
        <Input autoComplete="off" disabled={busy} data-testid="existing-account-username" />
      </Form.Item>
      <Form.Item name="password" label="Mật khẩu ban đầu" rules={[{ required: true, min: 8 }]}>
        <Input.Password autoComplete="new-password" disabled={busy} data-testid="existing-account-password" />
      </Form.Item>
      <Form.Item name="email" label="Email" rules={[{ type: "email" }]}>
        <Input autoComplete="off" disabled={busy} data-testid="existing-account-email" />
      </Form.Item>
      <Button type="primary" htmlType="submit" loading={busy} data-testid="existing-account-enable-login">Bật Viettel SSO</Button>
    </Form>
  </Modal>;
}
