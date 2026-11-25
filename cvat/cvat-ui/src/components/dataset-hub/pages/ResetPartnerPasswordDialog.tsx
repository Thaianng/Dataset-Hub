import { formatMessage, translate } from "i18n";
import { useState } from "react";
import {
  Alert, Button, Input, Modal, Space, Typography,
} from "antd";
import type { ButtonProps } from "antd";
import { CopyOutlined, ReloadOutlined } from "@ant-design/icons";
import { resetPartnerMemberPassword, type PartnerMember } from "../api/client";

const confirmButton: ButtonProps & { "data-testid": string } = { "data-testid": "partner-reset-password-confirm" };
// No look-alike characters (0/O, 1/l/I) so a password read aloud or copied by hand still works.
const ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789";

function generatePassword(length = 12): string {
  const values = crypto.getRandomValues(new Uint32Array(length));
  return Array.from(values, (value) => ALPHABET[value % ALPHABET.length]).join("");
}

/** Partner administrators set a new password for one ordinary team member and hand it over themselves. */
export default function ResetPartnerPasswordDialog({
  member, onClose,
}: { member: PartnerMember | null; onClose: () => void }): JSX.Element {
  const [password, setPassword] = useState(generatePassword);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [copied, setCopied] = useState(false);
  async function save(): Promise<void> {
    if (!member) return;
    setBusy(true); setError(null);
    try {
      await resetPartnerMemberPassword(member.id, password);
      setDone(true);
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  async function copy(): Promise<void> {
    try {
      await navigator.clipboard.writeText(`${member?.name ?? ""}\t${password}`);
      setCopied(true);
    } catch { setCopied(false); }
  }
  return <Modal rootClassName="dataset-hub-page" open={member !== null}
    title={formatMessage("Đặt lại mật khẩu {0}", [String(member?.name ?? "")])}
    onCancel={onClose} onOk={done ? onClose : () => { void save(); }}
    okText={translate(done ? "Xong" : "Đặt mật khẩu")} cancelText={translate("Hủy")} confirmLoading={busy}
    okButtonProps={{ ...confirmButton, disabled: password.length < 8 }}
    cancelButtonProps={{ disabled: busy, style: done ? { display: "none" } : undefined }}
    closable={!busy} maskClosable={false} keyboard={!busy}>
    <div data-testid="partner-reset-password-dialog">
      {done ? <Alert type="success" showIcon data-testid="partner-reset-password-done"
        message={translate("Đã đặt mật khẩu mới")}
        description={translate("Gửi mật khẩu này cho thành viên. Phiên đăng nhập cũ của họ đã bị đăng xuất.")} /> :
        <p>{translate("Mật khẩu cũ sẽ hết hiệu lực ngay và thành viên bị đăng xuất khỏi mọi phiên đang mở. Nhãn và công việc được giữ nguyên.")}</p>}
      <label className="partner-reset-password-field">
        <Typography.Text strong>{translate("Mật khẩu mới")}</Typography.Text>
        <Space.Compact style={{ width: "100%" }}>
          <Input value={password} readOnly={done} data-testid="partner-reset-password-input" autoComplete="new-password"
            spellCheck={false} style={{ fontFamily: "var(--font-mono, monospace)" }}
            onChange={(event) => { setPassword(event.target.value); setCopied(false); }} />
          {!done && <Button icon={<ReloadOutlined />} aria-label={translate("Tạo mật khẩu khác")}
            onClick={() => { setPassword(generatePassword()); setCopied(false); }} />}
          <Button icon={<CopyOutlined />} onClick={() => { void copy(); }} data-testid="partner-reset-password-copy">
            {translate(copied ? "Đã chép" : "Chép")}</Button>
        </Space.Compact>
        {!done && password.length < 8 && <Typography.Text type="danger">{translate("Mật khẩu cần ít nhất 8 ký tự.")}</Typography.Text>}
      </label>
      {error && <Alert type="error" showIcon message={translate("Chưa đặt được mật khẩu")} description={error}
        data-testid="partner-reset-password-error" />}
    </div>
  </Modal>;
}
