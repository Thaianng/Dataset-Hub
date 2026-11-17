import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { Alert, Modal } from "antd";
import type { ButtonProps } from "antd";
import { deletePartnerMember, type PartnerMember } from "../api/client";

const confirmButton: ButtonProps & { "data-testid": string } = {
  danger: true, "data-testid": "partner-delete-member-confirm",
};

export default function DeletePartnerMemberDialog({
  member, onClose, refresh,
}: { member: PartnerMember | null; onClose: () => void; refresh: () => Promise<void> }): JSX.Element {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function remove(): Promise<void> {
    if (!member) return;
    setBusy(true); setError(null);
    try {
      await deletePartnerMember(member.id);
      await refresh();
      onClose();
    } catch (failure) { setError(String(failure)); } finally { setBusy(false); }
  }
  return <Modal open={member !== null} title={formatMessage("Xóa tài khoản {0}?", [String(member?.name ?? "")])}
    onCancel={onClose} onOk={() => { void remove(); }}
    okText={translate("Xóa tài khoản")} cancelText={translate("Hủy")} confirmLoading={busy} okButtonProps={confirmButton}
    cancelButtonProps={{ disabled: busy }} closable={!busy} maskClosable={false} keyboard={!busy}>
    <div data-testid="partner-delete-member-dialog">
      <p>{translate("Tài khoản sẽ bị xóa vĩnh viễn. Job chuyển về chưa phân công; nhãn, kết quả duyệt từng ảnh và issue được giữ nguyên.")}</p>
      {error && <Alert type="error" showIcon message={translate("Chưa xóa được tài khoản")} description={error}
        data-testid="partner-delete-member-error" />}
    </div>
  </Modal>;
}
