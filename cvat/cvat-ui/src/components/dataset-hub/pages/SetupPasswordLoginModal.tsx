import { formatMessage, translate } from "i18n";
import { useState } from "react";
import {
  Alert, Button, Form, Input, Modal, Typography,
} from "antd";
import { setupPasswordLogin } from "../api/client";
import type { AdminUserResponse } from "../api/types";

export default function SetupPasswordLoginModal({ user, onClose, onSaved }: {
  user: AdminUserResponse;
  onClose: () => void;
  onSaved: () => void;
}): React.JSX.Element {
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

  return <Modal open title={formatMessage("Đặt mật khẩu đăng nhập: {0}", [String(user.display_name)])} footer={null}
    closable={!busy} maskClosable={!busy} keyboard={!busy} onCancel={onClose}>
    <Typography.Paragraph>{translate("Mật khẩu này dùng để đăng nhập trực tiếp vào CVAT và Dataset Hub. API key, dataset và quyền truy cập được giữ nguyên.")}</Typography.Paragraph>
    {error && <Alert type="error" showIcon message={error} />}
    <Form layout="vertical" initialValues={{ username: user.display_name, email: "" }} onFinish={save}>
      <Form.Item name="username" label={translate("Tên đăng nhập")} rules={[{ required: true }]}>
        <Input autoComplete="off" disabled={busy} data-testid="existing-account-username" />
      </Form.Item>
      <Form.Item name="password" label={translate("Mật khẩu mới")} rules={[{ required: true, min: 8 }]}>
        <Input.Password autoComplete="new-password" disabled={busy} data-testid="existing-account-password" />
      </Form.Item>
      <Form.Item name="email" label={translate("Email")} rules={[{ type: "email" }]}>
        <Input autoComplete="off" disabled={busy} data-testid="existing-account-email" />
      </Form.Item>
      <Button type="primary" htmlType="submit" loading={busy} data-testid=
        "existing-account-enable-login">{translate("Lưu mật khẩu")}</Button>
    </Form>
  </Modal>;
}
