import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Form, Input, Modal, Select,
} from "antd";
import { useState } from "react";
import { useCurrentUser } from "../../api/useCurrentUser";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import {
  ApiError,
  getDatasetAuditLog,
  listDatasetMembers,
  removeDatasetMember,
  upsertDatasetMember,
} from "../../api/client";
import type { DatasetRole } from "../../api/types";
import { Icon } from "../../components/hf/icons";

const AUDIT_ACTION_LABEL: Record<string, string> = {
  "dataset.created": "Tạo dataset",
  "dataset.deleted": "Xoá dataset",
  "member.upserted": "Thêm/đổi role thành viên",
  "member.removed": "Gỡ thành viên",
  "user.created": "Tạo user",
  "publish_request.created": "Gửi yêu cầu publish",
  "publish_request.approved": "Duyệt yêu cầu publish",
  "publish_request.rejected": "Từ chối yêu cầu publish",
};

/** Nhãn tiếng Việt cho các khoá trong AuditLogEntry.detail. Khoá lạ thì
 * hiện nguyên tên, không nuốt mất thông tin. */
const AUDIT_DETAIL_LABEL: Record<string, string> = {
  slug: "Slug",
  role: "Vai trò",
  user_id: "User",
  delete_at: "Hạn xoá",
  status: "Trạng thái",
  visibility: "Hiển thị",
  note: "Ghi chú",
  request_id: "Mã yêu cầu",
  reviewed_by: "Người duyệt",
  requested_by: "Người gửi",
};

function formatAuditValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "có" : "không";
  if (typeof value === "string") {
    // Chuỗi ISO -> giờ địa phương; các chuỗi khác giữ nguyên.
    const asDate = Date.parse(value);
    if (/^\d{4}-\d{2}-\d{2}T/.test(value) && !Number.isNaN(asDate)) {
      return new Date(asDate).toLocaleString("vi-VN");
    }
    return value;
  }
  if (typeof value === "number") return value.toLocaleString("vi-VN");
  return JSON.stringify(value);
}

/**
 * Chia sẻ dataset cho user khác ngoài owner — xem/sửa GET/PUT/DELETE
 * /v1/datasets/{id}/members. Trang không tự kiểm "mình có phải owner không"
 * (DatasetResponse không có owner_id, chỉ có display_name) — mọi user xem
 * được tab này (viewer trở lên), nhưng chỉ owner/admin thao tác PUT/DELETE
 * thành công; user khác bấm sẽ thấy lỗi 403 từ backend, đúng cách InfoTab xử
 * lý nút Sửa/Xoá dataset.
 */
export default function MembersTab({ datasetId }: { datasetId: string }): React.JSX.Element {
  const [displayName, setDisplayName] = useState("");
  const [role, setRole] = useState<DatasetRole>("viewer");
  const [inviting, setInviting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const user = useCurrentUser();
  const client = useQueryClient();
  const scope = ["dataset", user?.user_id, datasetId];
  const membersQuery = useQuery({
    queryKey: [...scope, "members"],
    queryFn: ({ signal }) => listDatasetMembers(datasetId, signal),
    staleTime: 5000,
  });
  const auditQuery = useQuery({
    queryKey: [...scope, "audit-log", 50, 0],
    queryFn: ({ signal }) => getDatasetAuditLog(datasetId, 50, 0, signal),
    staleTime: 5000,
  });
  const members = membersQuery.isError ? null : membersQuery.data ?? null;
  const loadError = membersQuery.error?.message ?? null;
  const auditForbidden = auditQuery.error instanceof ApiError && auditQuery.error.status === 403;
  const auditEntries = auditQuery.isError ? null : auditQuery.data?.items ?? null;
  const auditError = auditForbidden ? null : auditQuery.error?.message ?? null;
  function refreshAccess(): void {
    void client.invalidateQueries({ queryKey: ["current-user"] });
    void client.invalidateQueries({ queryKey: scope });
    void client.invalidateQueries({ queryKey: ["hub", user?.user_id] });
  }

  async function handleAdd(): Promise<void> {
    if (!displayName.trim()) return;
    setBusy(true);
    setActionError(null);
    try {
      await upsertDatasetMember(datasetId, { display_name: displayName.trim(), role });
      setInviting(false);
      setDisplayName("");
      setRole("viewer");
      refreshAccess();
    } catch (err) {
      setActionError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleRoleChange(userId: string, nextRole: DatasetRole): Promise<void> {
    setActionError(null);
    const target = members?.find((member) => member.user_id === userId);
    if (!target) return;
    try {
      await upsertDatasetMember(datasetId, { display_name: target.display_name, role: nextRole });
      refreshAccess();
    } catch (err) {
      setActionError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    }
  }

  async function handleRemove(userId: string): Promise<void> {
    setActionError(null);
    try {
      await removeDatasetMember(datasetId, userId);
      refreshAccess();
    } catch (err) {
      setActionError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    }
  }

  return (
    <div className="sharing-panel">
      <DatasetTabHeader title="Quyền truy cập dữ liệu" description=
        "Chia sẻ quyền xem hoặc chỉnh sửa dataset. Vai trò gán nhãn được cấu hình tại Đội ngũ & quota."
      actions={<><span className="hub-tab-count">{members?.length ?? "—"} thành viên</span>
        <button type="button" className="btn primary" data-testid="member-invite-open" onClick={() => setInviting(true)}>+ Thêm thành viên</button></>} />

      <div className="sharing-content">
        {actionError && !inviting && <div className="sharing-error" role="alert">{actionError}</div>}
        <Modal title="Thêm thành viên" visible={inviting} onCancel={() => setInviting(false)} footer={null}
          closable={!busy} maskClosable={!busy} keyboard={!busy}>
          <p>Chọn tài khoản đã được quản trị viên tạo.</p>
          <Form layout="vertical" onFinish={() => { void handleAdd(); }}>
            <Form.Item label="Tên hiển thị" htmlFor="member-invite-name">
              <Input id="member-invite-name" data-testid="member-invite-name" value={displayName} onChange={
                (event) => setDisplayName(event.target.value)} placeholder="Nhập chính xác tên user" disabled={busy} />
            </Form.Item>
            <Form.Item label="Vai trò" htmlFor="member-invite-role">
              <Select<DatasetRole> id="member-invite-role" data-testid="member-invite-role" value={role} onChange={
                setRole} disabled={busy}
              options={[{ value: "viewer", label: "Viewer · chỉ xem" }, {
                value: "editor",
                label:
                   "Editor · xem và sửa",
              }]} />
            </Form.Item>
            {actionError && <Alert type="error" showIcon message={actionError} style={{ marginBottom: 16 }} />}
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <Button disabled={busy} onClick={() => setInviting(false)}>Hủy</Button>
              <Button type="primary" htmlType="submit" loading={busy} disabled={!displayName.trim()} data-testid=
                "member-invite-submit">Thêm thành viên</Button>
            </div>
          </Form>
        </Modal>

        <section className="sharing-members-card">
          <div className="sharing-section-heading">
            <span><Icon name="users" /></span>
            <div><h3>Danh sách thành viên</h3><p>Chủ sở hữu và admin luôn có toàn quyền.</p></div>
          </div>

          {loadError && <div className="sharing-error" role="alert">{loadError}</div>}
          {!members && !loadError && <div className="sharing-empty">Đang tải danh sách thành viên…</div>}
          {members?.length === 0 && <div className="sharing-empty"><Icon name=
            "users" /><strong>Chưa chia sẻ cho ai</strong><p>Bấm “Thêm thành viên” để cấp quyền.</p></div>}
          {members && members.length > 0 && (
            <div className="sharing-member-list">
              {members.map((member) => (
                <article className="sharing-member-row" key={member.user_id}>
                  <span className="sharing-member-avatar">{member.display_name.slice(0, 1).toUpperCase()}</span>
                  <div className="sharing-member-identity"><strong>{member.display_name}
                  </strong><small>Được thêm bởi {member.added_by} · {
                    new Date(member.created_at).toLocaleString("vi-VN")}</small></div>
                  <label className="sharing-role-select">
                    <span>Vai trò</span>
                    <select value={member.role} onChange={(event) => handleRoleChange(member.user_id,
                      event.target.value as DatasetRole)}>
                      <option value="viewer">Viewer</option>
                      <option value="editor">Editor</option>
                    </select>
                  </label>
                  <button type="button" className="sharing-remove-button" onClick={() => handleRemove(member.user_id)} aria-label={`Gỡ ${member.display_name}`}>
                    <Icon name="trash" /> Gỡ
                  </button>
                </article>
              ))}
            </div>
          )}
        </section>

        <details className="sharing-audit-card">
          <summary data-testid="member-audit-toggle">Nhật ký thay đổi quyền</summary>
          {auditError && <div className="sharing-error" role="alert">{auditError}</div>}
          {auditForbidden && <div className="sharing-audit-locked"><Icon name=
            "lock" /><span><strong>Nhật ký được bảo vệ</strong><small>Chỉ chủ sở hữu hoặc admin có thể xem.</small></span></div>}
          {auditEntries?.length === 0 && <div className="sharing-empty">Chưa có thay đổi quyền nào được ghi nhận.</div>}
          {auditEntries && auditEntries.length > 0 && (
            <div className="sharing-audit-list">
              {auditEntries.map((entry) => (
                <article key={entry.audit_id} className="sharing-audit-row">
                  <span className="sharing-audit-dot" />
                  <div><strong>{AUDIT_ACTION_LABEL[entry.action] ?? entry.action}</strong><small>{entry.actor ??
                     "Service key"} · {new Date(entry.at).toLocaleString("vi-VN")}</small></div>
                  {Object.keys(entry.detail).length > 0 && (
                    <details className="sharing-audit-detail">
                      <summary>Chi tiết</summary>
                      <dl>
                        {Object.entries(entry.detail).map(([key, value]) => (
                          <div key={key}>
                            <dt>{AUDIT_DETAIL_LABEL[key] ?? key}</dt>
                            <dd>{formatAuditValue(value)}</dd>
                          </div>
                        ))}
                      </dl>
                    </details>
                  )}
                </article>
              ))}
            </div>
          )}
        </details>
      </div>
    </div>
  );
}
