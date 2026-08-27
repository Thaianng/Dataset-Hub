import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import "../components/hf/hf-list.css";
import {
  ApiError,
  createUser,
  deleteUser,
  listUsers,
  searchDatasets,
  updateUser,
  upsertDatasetMember,
} from "../api/client";
import type {
  AdminUserResponse,
  DatasetResponse,
  DatasetRole,
  UserCreateResponse,
} from "../api/types";
import { Icon } from "../components/hf/icons";
import { useCurrentUser } from "../api/useCurrentUser";

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? `${error.status}: ${error.message}` : String(error);
}

function formatCreatedAt(value: string): string {
  return new Intl.DateTimeFormat("vi-VN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

async function loadAllDatasets(): Promise<DatasetResponse[]> {
  const firstPage = await searchDatasets({ limit: 500, offset: 0 });
  if (firstPage.items.length >= firstPage.total) return firstPage.items;

  const offsets = Array.from(
    { length: Math.ceil((firstPage.total - firstPage.items.length) / 500) },
    (_, index) => firstPage.items.length + index * 500,
  );
  const pages = await Promise.all(
    offsets.map((offset) => searchDatasets({ limit: 500, offset })),
  );
  return [firstPage, ...pages].flatMap((page) => page.items);
}

async function grantDatasetAccess(
  datasetId: string,
  displayName: string,
  role: DatasetRole,
): Promise<void> {
  let lastError: unknown = new Error("Dataset access request did not run");
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      await upsertDatasetMember(datasetId, { display_name: displayName, role });
      return;
    } catch (error) {
      lastError = error;
      if (attempt < 2) {
        console.warn("Retrying dataset access grant", {
          datasetId,
          displayName,
          role,
          attempt,
          error,
        });
      }
    }
  }
  throw lastError;
}

/**
 * Creates a user and displays the returned API key exactly once. Authorization
 * remains enforced by POST /v1/admin/users; this page only presents the admin UI.
 */
export default function AdminUsersPage() {
  const currentUser = useCurrentUser();
  const [displayName, setDisplayName] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<UserCreateResponse | null>(null);
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState<string | null>(null);
  const [users, setUsers] = useState<AdminUserResponse[]>([]);
  const [usersLoading, setUsersLoading] = useState(true);
  const [usersError, setUsersError] = useState<string | null>(null);
  const [editingUserId, setEditingUserId] = useState<string | null>(null);
  const [editDisplayName, setEditDisplayName] = useState("");
  const [editIsAdmin, setEditIsAdmin] = useState(false);
  const [savingUserId, setSavingUserId] = useState<string | null>(null);
  const [deleteTargetId, setDeleteTargetId] = useState<string | null>(null);
  const [datasets, setDatasets] = useState<DatasetResponse[]>([]);
  const [datasetsLoading, setDatasetsLoading] = useState(false);
  const [datasetsError, setDatasetsError] = useState<string | null>(null);
  const [datasetQuery, setDatasetQuery] = useState("");
  const [selectedDatasetIds, setSelectedDatasetIds] = useState<string[]>([]);
  const [grantRole, setGrantRole] = useState<DatasetRole>("viewer");
  const [grantBusy, setGrantBusy] = useState(false);
  const [grantError, setGrantError] = useState<string | null>(null);
  const [grantedDatasetIds, setGrantedDatasetIds] = useState<string[]>([]);

  async function refreshUsers(): Promise<void> {
    setUsersError(null);
    try {
      setUsers(await listUsers());
    } catch (err) {
      setUsersError(errorMessage(err));
    } finally {
      setUsersLoading(false);
    }
  }

  useEffect(() => {
    let active = true;
    listUsers()
      .then((response) => {
        if (active) setUsers(response);
      })
      .catch((err: unknown) => {
        if (active) setUsersError(errorMessage(err));
      })
      .finally(() => {
        if (active) setUsersLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!created || created.is_admin) return;
    let active = true;
    setDatasetsLoading(true);
    setDatasetsError(null);
    loadAllDatasets()
      .then((response) => {
        if (active) setDatasets(response);
      })
      .catch((err: unknown) => {
        if (active) setDatasetsError(errorMessage(err));
      })
      .finally(() => {
        if (active) setDatasetsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [created]);

  async function handleCreate(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const normalizedDisplayName = displayName.trim();
    if (normalizedDisplayName === "") return;

    setBusy(true);
    setError(null);
    try {
      const user = await createUser({
        display_name: normalizedDisplayName,
        is_admin: isAdmin,
      });
      setCreated(user);
      setCopied(false);
      setCopyError(null);
      setDatasets([]);
      setDatasetQuery("");
      setSelectedDatasetIds([]);
      setGrantedDatasetIds([]);
      setGrantRole("viewer");
      setGrantError(null);
      setDisplayName("");
      setIsAdmin(false);
      void refreshUsers();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleCopy(): Promise<void> {
    if (!created) return;

    setCopyError(null);
    try {
      await navigator.clipboard.writeText(created.api_key);
      setCopied(true);
    } catch (err) {
      setCopied(false);
      setCopyError(`Không thể sao chép tự động: ${String(err)}`);
    }
  }

  function dismissCreatedUser(): void {
    setCreated(null);
    setCopied(false);
    setCopyError(null);
    setDatasets([]);
    setSelectedDatasetIds([]);
    setGrantedDatasetIds([]);
    setGrantError(null);
  }

  function toggleDataset(datasetId: string): void {
    setSelectedDatasetIds((current) =>
      current.includes(datasetId)
        ? current.filter((currentId) => currentId !== datasetId)
        : [...current, datasetId],
    );
    setGrantError(null);
  }

  async function handleGrantDatasets(): Promise<void> {
    if (!created || selectedDatasetIds.length === 0) return;

    setGrantBusy(true);
    setGrantError(null);
    const completedIds: string[] = [];
    try {
      for (const datasetId of selectedDatasetIds) {
        await grantDatasetAccess(datasetId, created.display_name, grantRole);
        completedIds.push(datasetId);
      }
      setGrantedDatasetIds((current) => [...new Set([...current, ...completedIds])]);
      setSelectedDatasetIds([]);
      await refreshUsers();
    } catch (err) {
      setGrantedDatasetIds((current) => [...new Set([...current, ...completedIds])]);
      setSelectedDatasetIds((current) => current.filter((id) => !completedIds.includes(id)));
      setGrantError(
        `Đã cấp ${completedIds.length}/${selectedDatasetIds.length} dataset. Lỗi tiếp theo: ${errorMessage(err)}`,
      );
    } finally {
      setGrantBusy(false);
    }
  }

  function beginEditing(user: AdminUserResponse): void {
    setEditingUserId(user.user_id);
    setEditDisplayName(user.display_name);
    setEditIsAdmin(user.is_admin);
    setDeleteTargetId(null);
    setUsersError(null);
  }

  async function saveUser(userId: string): Promise<void> {
    const normalizedDisplayName = editDisplayName.trim();
    if (normalizedDisplayName === "") return;

    setSavingUserId(userId);
    setUsersError(null);
    try {
      const updated = await updateUser(userId, {
        display_name: normalizedDisplayName,
        is_admin: editIsAdmin,
      });
      setUsers((current) => current.map((user) => (user.user_id === userId ? updated : user)));
      setEditingUserId(null);
    } catch (err) {
      setUsersError(errorMessage(err));
    } finally {
      setSavingUserId(null);
    }
  }

  async function confirmDelete(userId: string): Promise<void> {
    setSavingUserId(userId);
    setUsersError(null);
    try {
      await deleteUser(userId);
      setDeleteTargetId(null);
      setUsers((current) => current.filter((user) => user.user_id !== userId));
    } catch (err) {
      setUsersError(errorMessage(err));
    } finally {
      setSavingUserId(null);
    }
  }

  const visibleUsers = users.filter((user) => user.is_active);
  const activeUsers = visibleUsers.length;
  const adminUsers = visibleUsers.filter((user) => user.is_admin).length;
  const datasetGrants = visibleUsers.reduce((total, user) => total + user.datasets.length, 0);
  const normalizedDatasetQuery = datasetQuery.trim().toLocaleLowerCase("vi");
  const availableDatasets = datasets.filter(
    (dataset) =>
      !grantedDatasetIds.includes(dataset.dataset_id)
      && (normalizedDatasetQuery === ""
        || dataset.pretty_name.toLocaleLowerCase("vi").includes(normalizedDatasetQuery)
        || dataset.slug.toLocaleLowerCase("vi").includes(normalizedDatasetQuery)),
  );

  return (
    <div className="hf-scope admin-users-page">
      <header className="topbar wizard-topbar">
        <Link className="brand" to="/datasets">
          <span className="brandmark" />
          Dataset Hub
        </Link>
        <span className="topbar-divider" />
        <span className="topbar-context">Quản lý truy cập</span>
        <div className="spacer" />
        <Link className="toplink wizard-exit" to="/datasets">
          <span aria-hidden="true">←</span> Về danh sách
        </Link>
      </header>

      <main className="admin-users-shell">
        <header className="admin-users-hero">
          <div className="admin-users-hero-icon" aria-hidden="true">
            <Icon name="users" />
          </div>
          <div>
            <span className="wizard-eyebrow">Access management</span>
            <h1>Tạo User API</h1>
            <p>Cấp danh tính và API key riêng để truy cập Dataset Hub an toàn.</p>
          </div>
        </header>

        <section className="user-directory-card">
          <header className="user-directory-header">
            <div>
              <span className="wizard-eyebrow">User directory</span>
              <h2>Người dùng hệ thống</h2>
              <p>Quản lý danh tính, trạng thái API key và phạm vi dataset của từng user.</p>
            </div>
            <div className="user-directory-stats">
              <div><strong>{activeUsers}</strong><span>Đang hoạt động</span></div>
              <div><strong>{adminUsers}</strong><span>Admin</span></div>
              <div><strong>{datasetGrants}</strong><span>Liên kết dataset</span></div>
            </div>
          </header>

          <div className="user-key-explanation">
            <Icon name="lock" />
            <p><strong>Không thể xem lại API key cũ.</strong> Database chỉ lưu SHA-256 hash để xác thực. Cột API key bên dưới chỉ cho biết key còn hiệu lực hay đã bị thu hồi.</p>
          </div>

          {usersError && <div className="user-form-error user-directory-error" role="alert">{usersError}</div>}

          {usersLoading ? (
            <div className="user-directory-loading">Đang tải danh sách người dùng…</div>
          ) : visibleUsers.length === 0 ? (
            <div className="user-directory-empty">Chưa có người dùng nào.</div>
          ) : (
            <div className="user-directory-list">
              {visibleUsers.map((user) => {
                const editing = editingUserId === user.user_id;
                const deleting = deleteTargetId === user.user_id;
                const isCurrentUser = currentUser?.user_id === user.user_id;
                return (
                  <article className={`user-directory-row${!user.is_active ? " disabled" : ""}`} key={user.user_id}>
                    <div className="user-directory-main">
                      <span className="user-avatar" aria-hidden="true">
                        {user.display_name.slice(0, 1).toUpperCase()}
                      </span>

                      {editing ? (
                        <div className="user-inline-editor">
                          <label>
                            <span>Tên hiển thị</span>
                            <input value={editDisplayName} onChange={(event) => setEditDisplayName(event.target.value)} autoFocus />
                          </label>
                          <label className="user-inline-admin">
                            <input type="checkbox" checked={editIsAdmin} onChange={(event) => setEditIsAdmin(event.target.checked)} />
                            Quyền admin
                          </label>
                        </div>
                      ) : (
                        <div className="user-directory-identity">
                          <div>
                            <strong>{user.display_name}</strong>
                            {isCurrentUser && <span className="user-you-badge">Bạn</span>}
                            {user.is_admin && <span className="user-admin-badge">Admin</span>}
                            {!user.is_active && <span className="user-disabled-badge">Đã vô hiệu hoá</span>}
                          </div>
                          <code>{user.user_id}</code>
                          <small>Tạo {formatCreatedAt(user.created_at)}</small>
                        </div>
                      )}

                      <div className="user-key-status">
                        <span>API key</span>
                        <strong className={user.is_active && user.has_api_key ? "active" : "revoked"}>
                          <i />{user.is_active && user.has_api_key ? "Đang hiệu lực" : "Đã thu hồi"}
                        </strong>
                      </div>

                      <div className="user-dataset-count">
                        <span>Dataset có quyền</span>
                        <strong>{user.is_admin ? "Tất cả" : user.datasets.length}</strong>
                      </div>

                      <div className="user-row-actions">
                        {editing ? (
                          <>
                            <button type="button" className="user-text-button" onClick={() => setEditingUserId(null)} disabled={savingUserId === user.user_id}>Huỷ</button>
                            <button type="button" className="user-text-button primary" onClick={() => void saveUser(user.user_id)} disabled={savingUserId === user.user_id || editDisplayName.trim() === ""}>
                              {savingUserId === user.user_id ? "Đang lưu…" : "Lưu"}
                            </button>
                          </>
                        ) : (
                          <>
                            <button type="button" className="user-text-button" onClick={() => beginEditing(user)} disabled={!user.is_active}>Sửa</button>
                            <button type="button" className="user-text-button danger" onClick={() => { setDeleteTargetId(user.user_id); setEditingUserId(null); }} disabled={!user.is_active || isCurrentUser}>Xoá</button>
                          </>
                        )}
                      </div>
                    </div>

                    {!editing && (
                      <details className="user-dataset-access">
                        <summary>
                          <span><Icon name="stack" /> Dataset có thể truy cập</span>
                          <small>{user.is_admin ? "Quyền admin áp dụng toàn hệ thống" : `${user.datasets.length} dataset`}</small>
                        </summary>
                        <div className="user-dataset-access-list">
                          {user.is_admin && <div className="user-global-access"><Icon name="globe" /><span><strong>Toàn bộ Dataset Hub</strong><small>Có quyền đọc, sửa và quản trị mọi dataset.</small></span></div>}
                          {user.datasets.map((dataset) => (
                            <Link to={`/datasets/${encodeURIComponent(dataset.dataset_id)}`} key={dataset.dataset_id}>
                              <span><strong>{dataset.pretty_name}</strong><small>{dataset.slug}</small></span>
                              <em>{dataset.access_role === "owner" ? "Chủ sở hữu" : dataset.access_role === "editor" ? "Có thể sửa" : "Chỉ xem"}</em>
                            </Link>
                          ))}
                          {!user.is_admin && user.datasets.length === 0 && <p>Chưa sở hữu hoặc được chia sẻ dataset nào.</p>}
                        </div>
                      </details>
                    )}

                    {deleting && (
                      <div className="user-delete-confirm" role="alert">
                        <div><strong>Vô hiệu hoá {user.display_name}?</strong><span>API key sẽ bị thu hồi ngay. Dataset sở hữu và audit log vẫn được giữ nguyên.</span></div>
                        <button type="button" onClick={() => setDeleteTargetId(null)} disabled={savingUserId === user.user_id}>Huỷ</button>
                        <button type="button" className="danger" onClick={() => void confirmDelete(user.user_id)} disabled={savingUserId === user.user_id}>
                          {savingUserId === user.user_id ? "Đang xoá…" : "Xác nhận xoá"}
                        </button>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </section>

        <div className="admin-users-grid">
          <form className="user-create-card" onSubmit={handleCreate}>
            <div className="user-card-heading">
              <span className="user-card-step">01</span>
              <div>
                <h2>Thông tin người dùng</h2>
                <p>Tạo một danh tính riêng cho người hoặc dịch vụ cần truy cập.</p>
              </div>
            </div>

            <label className="user-name-field">
              <span>Tên hiển thị</span>
              <input
                value={displayName}
                onChange={(event) => setDisplayName(event.target.value)}
                placeholder="Ví dụ: nguyen-van-a"
                autoComplete="off"
                disabled={busy}
                required
              />
              <small>Tên này được dùng để nhận diện chủ sở hữu và lịch sử thao tác.</small>
            </label>

            <fieldset className="user-role-fieldset" disabled={busy}>
              <legend>Quyền hệ thống</legend>
              <label className={`user-role-option${!isAdmin ? " active" : ""}`}>
                <input
                  type="radio"
                  name="system-role"
                  checked={!isAdmin}
                  onChange={() => setIsAdmin(false)}
                />
                <span className="user-role-icon"><Icon name="users" /></span>
                <span className="user-role-copy">
                  <strong>Người dùng thường</strong>
                  <small>Chỉ truy cập dataset được sở hữu hoặc chia sẻ.</small>
                </span>
                <span className="user-role-check" aria-hidden="true"><Icon name="check" /></span>
              </label>

              <label className={`user-role-option danger${isAdmin ? " active" : ""}`}>
                <input
                  type="radio"
                  name="system-role"
                  checked={isAdmin}
                  onChange={() => setIsAdmin(true)}
                />
                <span className="user-role-icon"><Icon name="lock" /></span>
                <span className="user-role-copy">
                  <strong>Quản trị viên</strong>
                  <small>Xem và sửa mọi dataset, cấu hình và người dùng.</small>
                </span>
                <span className="user-role-check" aria-hidden="true"><Icon name="check" /></span>
              </label>
            </fieldset>

            {error && <div className="user-form-error" role="alert">{error}</div>}

            <div className="user-create-actions">
              <span><Icon name="lock" /> Hệ thống chỉ lưu hash của API key</span>
              <button
                type="submit"
                className="btn primary user-create-submit"
                disabled={busy || displayName.trim() === ""}
              >
                {busy ? "Đang tạo…" : "Tạo User API"}
                {!busy && <Icon name="arrow" />}
              </button>
            </div>
          </form>

          <aside className="user-security-card">
            <span className="user-security-icon"><Icon name="lock" /></span>
            <span className="wizard-eyebrow">Lưu ý bảo mật</span>
            <h2>API key chỉ hiển thị một lần</h2>
            <p>Sau khi tạo, hãy sao chép và gửi key qua kênh an toàn. Hệ thống chỉ lưu hash nên không thể lấy lại key gốc.</p>
            <ol>
              <li><span>1</span><div><strong>Sao chép ngay</strong><small>Đừng đóng trang trước khi lưu key.</small></div></li>
              <li><span>2</span><div><strong>Lưu ở nơi an toàn</strong><small>Ưu tiên secret manager, không gửi qua chat công khai.</small></div></li>
              <li><span>3</span><div><strong>Dùng đúng header</strong><small><code>X-API-Key: &lt;your-key&gt;</code></small></div></li>
            </ol>
          </aside>
        </div>

        {created && (
          <section className="user-credential-card" aria-live="polite">
            <header className="user-credential-heading">
              <span className="user-success-icon"><Icon name="check" /></span>
              <div>
                <span className="wizard-eyebrow">Tạo thành công</span>
                <h2>User API đã sẵn sàng</h2>
                <p>Sao chép credential của <strong>{created.display_name}</strong> trước khi hoàn tất.</p>
              </div>
              <span className={`user-role-badge${created.is_admin ? " admin" : ""}`}>
                {created.is_admin ? "Administrator" : "Standard user"}
              </span>
            </header>

            <div className="user-identity-grid">
              <div><span>Tên hiển thị</span><strong>{created.display_name}</strong></div>
              <div><span>User ID</span><code>{created.user_id}</code></div>
            </div>

            <div className="user-api-key-block">
              <div>
                <span>API key · chỉ hiển thị lần này</span>
                <code>{created.api_key}</code>
              </div>
              <button type="button" className={`user-copy-button${copied ? " copied" : ""}`} onClick={handleCopy}>
                <Icon name={copied ? "check" : "copy"} />
                {copied ? "Đã sao chép" : "Sao chép key"}
              </button>
            </div>

            {copyError && <div className="user-form-error" role="alert">{copyError}</div>}

            <section className="user-access-grant">
              <header className="user-access-grant-heading">
                <span className="user-card-step">02</span>
                <div>
                  <h3>Cấp quyền dataset</h3>
                  <p>Chọn những dataset mà <strong>{created.display_name}</strong> được phép truy cập.</p>
                </div>
                {grantedDatasetIds.length > 0 && (
                  <span className="user-granted-count"><Icon name="check" /> Đã cấp {grantedDatasetIds.length}</span>
                )}
              </header>

              {created.is_admin ? (
                <div className="user-admin-global-access">
                  <Icon name="globe" />
                  <div><strong>Admin đã có quyền trên toàn bộ dataset</strong><span>Không cần cấp quyền riêng cho từng dataset.</span></div>
                </div>
              ) : (
                <>
                  <div className="user-access-toolbar">
                    <label className="user-dataset-search">
                      <Icon name="search" />
                      <input value={datasetQuery} onChange={(event) => setDatasetQuery(event.target.value)} placeholder="Tìm theo tên hoặc slug dataset…" />
                    </label>
                    <div className="user-grant-role" aria-label="Quyền được cấp">
                      <button type="button" className={grantRole === "viewer" ? "active" : ""} onClick={() => setGrantRole("viewer")}>Chỉ xem</button>
                      <button type="button" className={grantRole === "editor" ? "active" : ""} onClick={() => setGrantRole("editor")}>Có thể sửa</button>
                    </div>
                  </div>

                  {datasetsError && <div className="user-form-error" role="alert">{datasetsError}</div>}
                  {datasetsLoading ? (
                    <div className="user-dataset-picker-empty">Đang tải danh sách dataset…</div>
                  ) : availableDatasets.length === 0 ? (
                    <div className="user-dataset-picker-empty">
                      {grantedDatasetIds.length === datasets.length && datasets.length > 0
                        ? "User đã được cấp tất cả dataset hiện có."
                        : "Không tìm thấy dataset phù hợp."}
                    </div>
                  ) : (
                    <div className="user-dataset-picker">
                      {availableDatasets.map((dataset) => {
                        const selected = selectedDatasetIds.includes(dataset.dataset_id);
                        return (
                          <label className={`user-dataset-option${selected ? " selected" : ""}`} key={dataset.dataset_id}>
                            <input type="checkbox" checked={selected} onChange={() => toggleDataset(dataset.dataset_id)} disabled={grantBusy} />
                            <span className="user-dataset-option-check"><Icon name="check" /></span>
                            <span className="user-dataset-option-copy">
                              <strong>{dataset.pretty_name}</strong>
                              <small>{dataset.slug} · {dataset.owner}</small>
                            </span>
                            <span className="user-dataset-assets">{dataset.n_assets.toLocaleString("vi-VN")} ảnh</span>
                          </label>
                        );
                      })}
                    </div>
                  )}

                  {grantError && <div className="user-form-error" role="alert">{grantError}</div>}

                  <div className="user-access-actions">
                    <span>{selectedDatasetIds.length > 0 ? `Đã chọn ${selectedDatasetIds.length} dataset` : "Chưa chọn dataset"}</span>
                    <button type="button" className="btn primary" onClick={() => void handleGrantDatasets()} disabled={grantBusy || selectedDatasetIds.length === 0}>
                      {grantBusy ? "Đang cấp quyền…" : `Cấp quyền ${grantRole === "viewer" ? "xem" : "sửa"}`}
                      {!grantBusy && <Icon name="arrow" />}
                    </button>
                  </div>
                </>
              )}
            </section>

            <footer className="user-credential-footer">
              <p><Icon name="lock" /> Sau khi xác nhận, key này sẽ không còn hiển thị trong UI.</p>
              <button type="button" className="btn primary" onClick={dismissCreatedUser}>
                Tôi đã lưu key <Icon name="check" />
              </button>
            </footer>
          </section>
        )}
      </main>
    </div>
  );
}
