import { useEffect, useState } from "react";
import {
  ApiError,
  getDatasetAuditLog,
  listDatasetMembers,
  removeDatasetMember,
  upsertDatasetMember,
} from "../../api/client";
import type { AuditLogEntry, DatasetMemberResponse, DatasetRole } from "../../api/types";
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

/**
 * Chia sẻ dataset cho user khác ngoài owner — xem/sửa GET/PUT/DELETE
 * /v1/datasets/{id}/members. Trang không tự kiểm "mình có phải owner không"
 * (DatasetResponse không có owner_id, chỉ có display_name) — mọi user xem
 * được tab này (viewer trở lên), nhưng chỉ owner/admin thao tác PUT/DELETE
 * thành công; user khác bấm sẽ thấy lỗi 403 từ backend, đúng cách InfoTab xử
 * lý nút Sửa/Xoá dataset.
 */
export default function MembersTab({ datasetId }: { datasetId: string }) {
  const [members, setMembers] = useState<DatasetMemberResponse[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [role, setRole] = useState<DatasetRole>("viewer");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [auditEntries, setAuditEntries] = useState<AuditLogEntry[] | null>(null);
  const [auditError, setAuditError] = useState<string | null>(null);
  // Chỉ owner/admin có quyền xem audit-log (cùng quyền quản lý member) — 403
  // với editor/viewer là hành vi mong đợi, không phải lỗi cần báo đỏ.
  const [auditForbidden, setAuditForbidden] = useState(false);

  function load() {
    listDatasetMembers(datasetId)
      .then((response) => {
        setMembers(response);
        setLoadError(null);
      })
      .catch((err: unknown) => {
        setLoadError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      });
  }

  function loadAudit() {
    getDatasetAuditLog(datasetId)
      .then((response) => {
        setAuditEntries(response.items);
        setAuditForbidden(false);
        setAuditError(null);
      })
      .catch((err: unknown) => {
        if (err instanceof ApiError && err.status === 403) {
          setAuditForbidden(true);
          setAuditError(null);
          return;
        }
        setAuditError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      });
  }

  useEffect(() => {
    load();
    loadAudit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId]);

  async function handleAdd() {
    if (!displayName.trim()) return;
    setBusy(true);
    setActionError(null);
    try {
      await upsertDatasetMember(datasetId, { display_name: displayName.trim(), role });
      setDisplayName("");
      setRole("viewer");
      load();
      loadAudit();
    } catch (err) {
      setActionError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleRoleChange(userId: string, nextRole: DatasetRole) {
    setActionError(null);
    const target = members?.find((member) => member.user_id === userId);
    if (!target) return;
    try {
      await upsertDatasetMember(datasetId, { display_name: target.display_name, role: nextRole });
      load();
      loadAudit();
    } catch (err) {
      setActionError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    }
  }

  async function handleRemove(userId: string) {
    setActionError(null);
    try {
      await removeDatasetMember(datasetId, userId);
      load();
      loadAudit();
    } catch (err) {
      setActionError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    }
  }

  return (
    <div className="sharing-panel">
      <header className="sharing-header">
        <span className="sharing-header-icon"><Icon name="users" /></span>
        <div>
          <span>Dataset sharing</span>
          <h2>Chia sẻ dataset</h2>
          <p>Quản lý những người có thể xem hoặc chỉnh sửa bộ dữ liệu này.</p>
        </div>
        <div className="sharing-total"><strong>{members?.length ?? "—"}</strong><span>Thành viên</span></div>
      </header>

      <div className="sharing-content">
        <section className="sharing-invite-card">
          <div className="sharing-section-heading">
            <span><Icon name="users" /></span>
            <div><h3>Thêm người vào dataset</h3><p>User cần được quản trị viên tạo trước khi cấp quyền.</p></div>
          </div>
          <div className="sharing-invite-form">
            <label>
              <span>Tên hiển thị</span>
              <input value={displayName} onChange={(event) => setDisplayName(event.target.value)} placeholder="Nhập chính xác tên user" disabled={busy} />
            </label>
            <label>
              <span>Vai trò</span>
              <select value={role} onChange={(event) => setRole(event.target.value as DatasetRole)} disabled={busy}>
                <option value="viewer">Viewer · chỉ xem</option>
                <option value="editor">Editor · xem và sửa</option>
              </select>
            </label>
            <button type="button" className="btn primary" onClick={handleAdd} disabled={busy || !displayName.trim()}>
              <Icon name="users" />{busy ? "Đang thêm…" : "Thêm thành viên"}
            </button>
          </div>
          <div className="sharing-role-hint">
            <span><strong>Viewer</strong> Xem dataset và dữ liệu.</span>
            <span><strong>Editor</strong> Thêm ảnh, nhãn và tạo version.</span>
          </div>
          {actionError && <div className="sharing-error" role="alert">{actionError}</div>}
        </section>

        <section className="sharing-members-card">
          <div className="sharing-section-heading">
            <span><Icon name="users" /></span>
            <div><h3>Thành viên đang được chia sẻ</h3><p>Owner và admin luôn có toàn quyền, không xuất hiện trong danh sách này.</p></div>
          </div>

          {loadError && <div className="sharing-error" role="alert">{loadError}</div>}
          {!members && !loadError && <div className="sharing-empty">Đang tải danh sách thành viên…</div>}
          {members?.length === 0 && <div className="sharing-empty"><Icon name="users" /><strong>Chưa chia sẻ cho ai</strong><p>Thêm thành viên bằng biểu mẫu phía trên.</p></div>}
          {members && members.length > 0 && (
            <div className="sharing-member-list">
              {members.map((member) => (
                <article className="sharing-member-row" key={member.user_id}>
                  <span className="sharing-member-avatar">{member.display_name.slice(0, 1).toUpperCase()}</span>
                  <div className="sharing-member-identity"><strong>{member.display_name}</strong><small>Được thêm bởi {member.added_by} · {new Date(member.created_at).toLocaleString("vi-VN")}</small></div>
                  <label className="sharing-role-select">
                    <span>Vai trò</span>
                    <select value={member.role} onChange={(event) => handleRoleChange(member.user_id, event.target.value as DatasetRole)}>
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

        <section className="sharing-audit-card">
          <div className="sharing-section-heading">
            <span><Icon name="clock" /></span>
            <div><h3>Nhật ký thay đổi quyền</h3><p>Ghi lại các thao tác quản trị và thay đổi thành viên.</p></div>
          </div>
          {auditError && <div className="sharing-error" role="alert">{auditError}</div>}
          {auditForbidden && <div className="sharing-audit-locked"><Icon name="lock" /><span><strong>Nhật ký được bảo vệ</strong><small>Chỉ chủ sở hữu hoặc admin có thể xem.</small></span></div>}
          {auditEntries?.length === 0 && <div className="sharing-empty">Chưa có thay đổi quyền nào được ghi nhận.</div>}
          {auditEntries && auditEntries.length > 0 && (
            <div className="sharing-audit-list">
              {auditEntries.map((entry) => (
                <article key={entry.audit_id} className="sharing-audit-row">
                  <span className="sharing-audit-dot" />
                  <div><strong>{AUDIT_ACTION_LABEL[entry.action] ?? entry.action}</strong><small>{entry.actor ?? "Service key"} · {new Date(entry.at).toLocaleString("vi-VN")}</small></div>
                  <details><summary>Chi tiết</summary><code>{JSON.stringify(entry.detail)}</code></details>
                </article>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
