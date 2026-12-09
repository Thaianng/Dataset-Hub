import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  useEffect, useRef, useState, type FormEvent,
} from "react";
import { Link } from "react-router-dom";
import {
  Alert, Button, Input, Modal, Tabs, Tag, Typography,
} from "antd";
import {
  DownOutlined, MinusOutlined, PlusOutlined, SearchOutlined, UpOutlined,
} from "@ant-design/icons";
import DatasetTabHeader from "../components/DatasetTabHeader";
import "../components/management-pages.css";
import "../components/hf/hf-list.css";
import {
  ApiError,
  type AnnotationPartner,
  createUser,
  getAnnotationPartners,
  deleteUser,
  listUsers,
  rotateUserApiKey,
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
import { ListSkeleton } from "../components/ui/skeleton";
import SetupPasswordLoginModal from "./SetupPasswordLoginModal";
import AnnotatorPerformancePanel from "./AnnotatorPerformancePanel";

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? `${error.status}: ${error.message}` : String(error);
}

function formatCreatedAt(value: string): string {
  return new Intl.DateTimeFormat(intlLocale, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

async function loadAllDatasets(): Promise<DatasetResponse[]> {
  const firstPage = await searchDatasets({ limit: 500, offset: 0 }, undefined);
  if (firstPage.items.length >= firstPage.total) return firstPage.items;

  const offsets = Array.from(
    { length: Math.ceil((firstPage.total - firstPage.items.length) / 500) },
    (_, index) => firstPage.items.length + (index * 500),
  );
  const pages = await Promise.all(
    offsets.map((offset) => searchDatasets({ limit: 500, offset }, undefined)),
  );
  return [firstPage, ...pages].flatMap((page) => page.items);
}

async function grantDatasetAccess(
  datasetId: string,
  displayName: string,
  role: DatasetRole,
): Promise<void> {
  let lastError: unknown = new Error(translate("Dataset access request did not run"));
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
const COLLAPSED_ROWS = 20;

type AccountGroup = { key: string; title: string; partner: string | null; users: AdminUserResponse[] };

/**
 * Places each annotator-side account in exactly one collapsible group: a partner's annotators under their
 * group, the partner's reviewers and administrators together (they review several groups), partner members
 * not yet in a group, then accounts outside any partner. Empty groups are dropped.
 */
function partnerAccountGroups(users: AdminUserResponse[], partners: AnnotationPartner[]): AccountGroup[] {
  const placed = new Set<string>();
  const byCvatId = new Map(users.filter((user) => user.cvat_user_id != null)
    .map((user) => [user.cvat_user_id as number, user]));
  const take = (ids: Iterable<number>): AdminUserResponse[] => {
    const found: AdminUserResponse[] = [];
    for (const id of ids) {
      const user = byCvatId.get(id);
      if (user && !placed.has(user.user_id)) { placed.add(user.user_id); found.push(user); }
    }
    return found.sort((a, b) => a.display_name.localeCompare(b.display_name, "vi", { numeric: true }));
  };
  const groups: AccountGroup[] = [];
  for (const partner of partners) {
    const reviewers = take(partner.members.filter((member) => member.reviewer || member.administrator)
      .map((member) => member.id));
    for (const group of partner.groups ?? []) {
      groups.push({
        key: `group-${group.id}`, title: group.name, partner: partner.name, users: take(group.annotator_ids),
      });
    }
    groups.push({
      key: `partner-${partner.id}-reviewers`, title: translate("Reviewer và quản trị"), partner: partner.name, users: reviewers,
    });
    groups.push({
      key: `partner-${partner.id}-ungrouped`,
      title: translate("Chưa vào nhóm"),
      partner: partner.name,
      users: take(partner.members.map((member) => member.id)),
    });
  }
  groups.push({
    key: "no-partner",
    title: translate("Không thuộc đối tác"),
    partner: null,
    users: users.filter((user) => !placed.has(user.user_id)),
  });
  return groups.filter((group) => group.users.length > 0);
}

export default function AdminUsersPage(): React.JSX.Element {
  const currentUser = useCurrentUser();
  const [accountSection, setAccountSection] = useState("annotators");
  const [directoryQuery, setDirectoryQuery] = useState("");
  const [directoryExpanded, setDirectoryExpanded] = useState(false);
  const [openGroups, setOpenGroups] = useState<ReadonlySet<string>>(new Set());
  const partnersQuery = useQuery({ queryKey: ["annotation-partners"], queryFn: ({ signal }) => getAnnotationPartners(signal) });
  const [displayName, setDisplayName] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("user_hub");
  const isAdmin = role === "admin_hub";
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<UserCreateResponse | null>(null);
  const [keyTarget, setKeyTarget] = useState<AdminUserResponse | null>(null);
  const [newKey, setNewKey] = useState<string | null>(null);
  const [keyBusy, setKeyBusy] = useState(false);
  const [keyError, setKeyError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState<string | null>(null);
  const client = useQueryClient();
  const usersKey = ["hub", currentUser?.user_id, "admin-users"];
  const usersQuery = useQuery({
    queryKey: usersKey,
    queryFn: ({ signal }) => listUsers(signal),
    staleTime: 5000,
  });
  const users = usersQuery.isError ? [] : usersQuery.data ?? [];
  const [loginTarget, setLoginTarget] = useState<AdminUserResponse | null>(null);
  const usersLoading = usersQuery.isPending;
  const [usersActionError, setUsersError] = useState<string | null>(null);
  const usersError = usersActionError ?? usersQuery.error?.message;
  const editNameInput = useRef<HTMLInputElement>(null);
  const [editingUserId, setEditingUserId] = useState<string | null>(null);
  useEffect(() => { editNameInput.current?.focus(); }, [editingUserId]);
  const [editDisplayName, setEditDisplayName] = useState("");
  const [editRole, setEditRole] = useState("user_hub");
  const [editEmail, setEditEmail] = useState("");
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
    await client.invalidateQueries({ queryKey: ["current-user"] });
    await client.invalidateQueries({ queryKey: usersKey });
    await client.invalidateQueries({ queryKey: ["dataset", currentUser?.user_id] });
  }

  useEffect(() => {
    if (!created || created.is_admin || created.is_annotator) return undefined;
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
        username: username.trim(),
        password,
        email: email.trim(),
        display_name: normalizedDisplayName,
        is_admin: isAdmin,
        is_annotator: role === "annotator",
      });
      setCreating(false);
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
      setUsername("");
      setPassword("");
      setEmail("");
      setRole("user_hub");
      void refreshUsers();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleCopy(): Promise<void> {
    if (!created?.api_key) return;

    setCopyError(null);
    try {
      await navigator.clipboard.writeText(created.api_key);
      setCopied(true);
    } catch (err) {
      setCopied(false);
      setCopyError(formatMessage("Không thể sao chép tự động: {0}", [String(String(err))]));
    }
  }

  async function regenerateKey(): Promise<void> {
    if (!keyTarget) return;
    setKeyBusy(true); setKeyError(null);
    try {
      const result = await rotateUserApiKey(keyTarget.user_id);
      setNewKey(result.api_key);
      void refreshUsers();
    } catch (reason) { setKeyError(errorMessage(reason)); } finally { setKeyBusy(false); }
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
    setSelectedDatasetIds((current) => (current.includes(datasetId) ?
      current.filter((currentId) => currentId !== datasetId) :
      [...current, datasetId]),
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
        formatMessage("Đã cấp {0}/{1} dataset. Lỗi tiếp theo: {2}", [String(completedIds.length), String(selectedDatasetIds.length), String(errorMessage(err))]),
      );
    } finally {
      setGrantBusy(false);
    }
  }

  function beginEditing(user: AdminUserResponse): void {
    setEditingUserId(user.user_id);
    setEditDisplayName(user.display_name);
    setEditRole(user.is_annotator ? "annotator" : user.is_admin ? "admin_hub" : "user_hub");
    setEditEmail(user.email ?? "");
    setDeleteTargetId(null);
    setUsersError(null);
  }

  async function saveUser(user: AdminUserResponse): Promise<void> {
    const userId = user.user_id;
    const normalizedDisplayName = editDisplayName.trim();
    if (normalizedDisplayName === "") return;
    const normalizedEmail = editEmail.trim();

    setSavingUserId(userId);
    setUsersError(null);
    try {
      await updateUser(userId, {
        display_name: normalizedDisplayName,
        is_admin: editRole === "admin_hub",
        is_annotator: editRole === "annotator",
        ...(user.has_password_login && normalizedEmail !== (user.email ?? "") ? { email: normalizedEmail } : {}),
      });
      await refreshUsers();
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
      await refreshUsers();
    } catch (err) {
      setUsersError(errorMessage(err));
    } finally {
      setSavingUserId(null);
    }
  }

  function openCreateUser(): void {
    setRole(accountSection === "annotators" ? "annotator" : "user_hub");
    setCreating(true);
  }

  // User đã khoá ở Hub nhưng chưa khoá xong bên CVAT vẫn phải hiện, nếu không
  // admin mất luôn đường bấm Xoá lại để chạy nốt phần CVAT còn thiếu.
  const visibleUsers = users.filter((user) => user.is_active || user.cvat_lockout_pending);
  const annotatorUsers = visibleUsers.filter((user) => user.is_annotator);
  const hubUsers = visibleUsers.filter((user) => !user.is_annotator);
  const sectionUsers = accountSection === "annotators" ? annotatorUsers : hubUsers;
  const normalizedDirectoryQuery = directoryQuery.trim().toLocaleLowerCase("vi");
  const matchingUsers = normalizedDirectoryQuery === "" ? sectionUsers : sectionUsers.filter((user) => user.display_name.toLocaleLowerCase("vi").includes(normalizedDirectoryQuery) ||
    user.user_id.toLocaleLowerCase("vi").includes(normalizedDirectoryQuery));
  // Large partner teams (hundreds of accounts) would push everything below the list off screen,
  // so the list starts collapsed to its first rows; searching always shows every match.
  const collapsible = accountSection !== "annotators" && normalizedDirectoryQuery === "" && matchingUsers.length > COLLAPSED_ROWS;
  const shownUsers = collapsible && !directoryExpanded ? matchingUsers.slice(0, COLLAPSED_ROWS) : matchingUsers;
  const accountGroups = accountSection === "annotators" && partnersQuery.data ?
    partnerAccountGroups(matchingUsers, partnersQuery.data) : null;
  const adminUsers = hubUsers.filter((user) => user.is_admin && user.is_active).length;
  const datasetGrants = hubUsers.reduce((total, user) => total + user.datasets.length, 0);
  const normalizedDatasetQuery = datasetQuery.trim().toLocaleLowerCase("vi");
  const availableDatasets = datasets.filter(
    (dataset) => !grantedDatasetIds.includes(dataset.dataset_id) &&
      (normalizedDatasetQuery === "" ||
        dataset.pretty_name.toLocaleLowerCase("vi").includes(normalizedDatasetQuery) ||
        dataset.slug.toLocaleLowerCase("vi").includes(normalizedDatasetQuery)),
  );

  function renderUser(user: AdminUserResponse): React.JSX.Element {
    const editing = editingUserId === user.user_id;
    const deleting = deleteTargetId === user.user_id;
    const isCurrentUser = currentUser?.user_id === user.user_id;
    return (
      <article className={`user-directory-row${!user.is_active ? " disabled" :
        ""}${user.cvat_lockout_pending ? " lockout-pending" : ""}`} key={user.user_id}>
        <div className={`user-directory-main${editing ? " editing" : ""}`}>
          <span className="user-avatar" aria-hidden="true">
            {user.display_name.slice(0, 1).toUpperCase()}
          </span>

          <div className="user-directory-identity">
            <div>
              <strong>{user.display_name}</strong>
              {isCurrentUser && <span className="user-you-badge">{translate("Bạn")}</span>}
              <span className="user-admin-badge">{user.is_annotator ? "Annotator" : user.is_admin ?
                "Admin Hub" : "User Hub"}</span>
              {!user.is_active && <span className="user-disabled-badge">{translate("Đã vô hiệu hoá")}</span>}
            </div>
            <code>{user.user_id}</code>
            {user.email && <small data-testid={`account-email-${user.user_id}`}>{user.email}</small>}
            <small>{`${translate("Tạo")} `}{formatCreatedAt(user.created_at)}</small>
            <Tag color={user.has_password_login ? "green" : "orange"}>{user.has_password_login ?
              translate("Tài khoản CVAT") : translate("Chỉ có API token")}</Tag>
          </div>

          <div className="user-key-status">
            <span>{user.is_annotator ? translate("Đăng nhập CVAT") : "API key"}</span>
            <strong className={user.is_active && (user.is_annotator ? user.has_password_login :
              user.has_api_key) ? "active" : "revoked"}>
              <i />{user.is_annotator ?
                user.has_password_login ? translate("Sẵn sàng") : "Chưa thiết lập" :
                user.is_active && user.has_api_key ? translate("Đang hiệu lực") : translate("Đã thu hồi")}
            </strong>
          </div>

          <div className="user-dataset-count">
            <span>{user.is_annotator ? "Phạm vi" : translate("Dataset có quyền")}</span>
            <strong>{user.is_annotator ? translate("Chỉ CVAT") : user.is_admin ? "Tất cả" : user.datasets.length}</
              strong>
          </div>

          {!editing && <div className="user-row-actions">
            <button type="button" className="user-text-button" data-testid={
              `account-edit-${user.user_id}`} onClick={() => beginEditing(user)} disabled={
              !user.is_active}>{translate("Sửa")}</button>
            {!user.is_annotator && <Button data-testid={`account-api-key-${user.user_id}`} disabled={
              !user.is_active} onClick={() => {
              setKeyTarget(user); setNewKey(null); setKeyError(null);
            }}>{translate("Cấp lại API key")}</Button>}
            {user.is_active && <Button onClick={() => setLoginTarget(user)} data-testid={
              `setup-login-${user.user_id}`}>{user.has_password_login ? translate("Đặt lại mật khẩu") :
                translate("Thiết lập đăng nhập")}</Button>}
            <button type="button" className="user-text-button danger" onClick={() => {
              setDeleteTargetId(user.user_id); setEditingUserId(null);
            }} disabled={(!user.is_active &&
                           !user.cvat_lockout_pending) || isCurrentUser}>{user.cvat_lockout_pending ?
                translate("Khoá nốt CVAT") : "Xoá"}</button>
          </div>}
        </div>

        {editing && <div className="user-edit-panel" data-testid={`account-edit-panel-${user.user_id}`}>
          <div className="user-inline-editor">
            <label>
              <span>{translate("Tên hiển thị")}</span>
              <input data-testid="account-edit-display-name" value={editDisplayName} onChange={
                (event) => setEditDisplayName(event.target.value)} ref={editNameInput} />
            </label>
            <label>
              <span>{translate("Quyền hệ thống")}</span>
              <select data-testid="account-edit-role" value={editRole} onChange={(event) => setEditRole(
                event.target.value)}>
                <option value="annotator">{translate("Annotator")}</option><option value="user_hub">{translate("User Hub")}</
                  option><option value="admin_hub">{translate("Admin Hub")}</option>
              </select>
            </label>
            <label>
              <span>{translate("Email")}</span>
              <input data-testid="account-edit-email" type="email" value={editEmail} autoComplete="off"
                onChange={(event) => setEditEmail(event.target.value)} disabled={!user.has_password_login}
                placeholder={user.has_password_login ? "ten@congty.vn" : translate("Thiết lập đăng nhập trước")} />
            </label>
          </div>
          <div className="user-edit-actions">
            <button type="button" className="user-text-button" data-testid="account-edit-cancel"
              onClick={() => setEditingUserId(null)} disabled={savingUserId === user.user_id}>{translate("Huỷ")}</button>
            <button type="button" className="user-text-button primary" data-testid="account-edit-save"
              onClick={() => { void saveUser(user); }} disabled={
                savingUserId === user.user_id || editDisplayName.trim() === ""}>
              {savingUserId === user.user_id ? "Đang lưu…" : "Lưu thay đổi"}
            </button>
          </div>
        </div>}

        {!editing && !user.is_annotator && (
          <details className="user-dataset-access">
            <summary>
              <span><Icon name="stack" />{` ${translate("Dataset có thể truy cập")}`}</span>
              <small>{user.is_admin ? translate("Quyền admin áp dụng toàn hệ thống") :
                `${user.datasets.length} dataset`}</small>
            </summary>
            <div className="user-dataset-access-list">
              {user.is_admin && <div className="user-global-access"><Icon name="globe" /
              ><span><strong>{translate("Toàn bộ Dataset Hub")}</
                strong><small>{translate("Có quyền đọc, sửa và quản trị mọi dataset.")}</small></span></div>}
              {user.datasets.map((dataset) => (
                <Link to={`/datasets/${encodeURIComponent(dataset.dataset_id)}`} key={dataset.dataset_id}>
                  <span><strong>{dataset.pretty_name}</strong><small>{dataset.slug}</small></span>
                  <em>{dataset.access_role === "owner" ? "Chủ sở hữu" :
                    dataset.access_role === "editor" ? "Có thể sửa" : "Chỉ xem"}</em>
                </Link>
              ))}
              {!user.is_admin && user.datasets.length === 0 &&
                             <p>{translate("Chưa sở hữu hoặc được chia sẻ dataset nào.")}</p>}
            </div>
          </details>
        )}

        {user.cvat_lockout_pending && !deleting && (
          <p className="user-lockout-pending" role="status">{translate("Quyền ở Hub đã thu hồi, nhưng chưa khoá được tài khoản CVAT. Bấm “Khoá nốt CVAT” để chạy lại.")}</p>
        )}

        {deleting && (
          <div className="user-delete-confirm" role="alert">
            <div>{user.cvat_lockout_pending ? (
              <><strong>{`${translate("Khoá nốt")} `}{user.display_name}{` ${translate("bên CVAT?")}`}</
                strong><span>{translate("Quyền ở Hub đã bị thu hồi từ lần trước; chỉ còn khoá tài khoản CVAT và chuyển công việc đang phụ trách.")}</span></>
            ) : (
              <><strong>{`${translate("Vô hiệu hoá")} `}{user.display_name}?</
                strong><span>{translate("API key sẽ bị thu hồi. Dataset và công việc đang phụ trách sẽ chuyển về tài khoản admin của bạn.")}</span></>
            )}</div>
            <button type="button" onClick={() => setDeleteTargetId(null)} disabled={
              savingUserId === user.user_id}>{translate("Huỷ")}</button>
            <button type="button" className="danger" onClick={() => {
              void confirmDelete(user.user_id);
            }} disabled={savingUserId === user.user_id}>
              {savingUserId === user.user_id ? "Đang xử lý…" : user.cvat_lockout_pending ?
                translate("Khoá nốt CVAT") : translate("Xác nhận xoá")}
            </button>
          </div>
        )}
      </article>
    );
  }

  return (
    <div className="admin-users-page hub-management-page" data-testid="AdminUsersPage">

      <main className="admin-users-shell">
        <DatasetTabHeader title={translate("Tài khoản")} description=
          {translate("Quản lý người dùng, API key và quyền truy cập chung cho Dataset Hub và CVAT.")}
        actions={<><Link to="/profile" className="btn" data-testid="accounts-my-profile">{translate("Hồ sơ cá nhân")}</Link>
          <button type="button" className="btn primary" data-testid="account-create-open" onClick={openCreateUser}
          >{translate("+ Tạo tài khoản")}</button></>} />

        <Tabs className="account-type-tabs" activeKey={accountSection} onChange={(key) => {
          setAccountSection(key); setDirectoryQuery(""); setDirectoryExpanded(false); setOpenGroups(new Set());
        }}
        items={[
          {
            key: "annotators",
            label: <span>{`${translate("Annotator")} `}<strong>{annotatorUsers.length}</strong></span>,
            children:
               null,
          },
          {
            key: "hub-users",
            label: <span>{`${translate("Người dùng Dataset Hub")} `}<strong>{hubUsers.length}</strong></span>,
            children: null,
          },
        ]} />

        <section className="user-directory-card">
          <header className="user-directory-header">
            <div>
              <h2>{accountSection === "annotators" ? translate("Danh sách annotator") : translate("Người dùng Dataset Hub")}</h2>
              <p>{accountSection === "annotators" ?
                translate("Tài khoản chỉ vào CVAT và thực hiện những job được giao.") :
                translate("Tài khoản quản lý dataset, thành viên và API key dùng cho CLI.")}</p>
            </div>
            <div className="user-directory-stats">
              <div><strong>{sectionUsers.filter((user) => user.is_active).length}</strong><span>{translate("Đang hoạt động")}</
                span></div>
              {accountSection === "annotators" ? (
                <div><strong>{sectionUsers.filter((user) => user.has_password_login).length}</
                  strong><span>{translate("Có đăng nhập web")}</span></div>
              ) : <>
                <div><strong>{adminUsers}</strong><span>{translate("Admin Hub")}</span></div>
                <div><strong>{datasetGrants}</strong><span>{translate("Liên kết dataset")}</span></div>
              </>}
            </div>
          </header>

          {usersError && <div className="user-form-error user-directory-error" role="alert">{usersError}</div>}

          {!usersLoading && sectionUsers.length > COLLAPSED_ROWS && <div className="user-directory-toolbar">
            <Input prefix={<SearchOutlined />} allowClear value={directoryQuery} data-testid="account-directory-search"
              aria-label={translate("Tìm tài khoản")} placeholder={translate("Tìm theo tên hoặc ID")}
              onChange={(event) => setDirectoryQuery(event.target.value)} />
            <span role="status">{formatMessage("{0}/{1} tài khoản", [String(shownUsers.length), String(sectionUsers.length)])}</span>
          </div>}

          {usersLoading ? (
            <ListSkeleton rows={5} height={52} label={translate("Đang tải danh sách người dùng")} />
          ) : sectionUsers.length === 0 || matchingUsers.length === 0 ? (
            <div className="user-directory-empty">{matchingUsers.length === 0 && sectionUsers.length > 0 ?
              translate("Không có kết quả") : <>{accountSection === "annotators" ? translate("Chưa có annotator nào.") :
                translate("Chưa có người dùng Dataset Hub nào.")}</>}</div>
          ) : (
            <>{accountGroups ? <div className="user-directory-list user-directory-groups" data-testid="account-groups">
              {accountGroups.map((group) => {
                // A search opens every group that still has a match, so results are never hidden.
                const open = normalizedDirectoryQuery !== "" || openGroups.has(group.key);
                return <section key={group.key} className="user-group" data-testid={`account-group-${group.key}`}>
                  <button type="button" className="user-group-header" aria-expanded={open}
                    aria-controls={`account-group-list-${group.key}`} disabled={normalizedDirectoryQuery !== ""}
                    onClick={() => setOpenGroups((current) => {
                      const next = new Set(current);
                      if (!next.delete(group.key)) next.add(group.key);
                      return next;
                    })}>
                    <span className="user-group-toggle" aria-hidden="true">{open ? <MinusOutlined /> : <PlusOutlined />}</span>
                    <strong>{group.title}</strong>
                    {group.partner && <span className="user-group-partner">{group.partner}</span>}
                    <span className="user-group-count">{formatMessage("{0} người", [String(group.users.length)])}</span>
                  </button>
                  {open && <div id={`account-group-list-${group.key}`}>{group.users.map(renderUser)}</div>}
                </section>;
              })}
            </div> : <div className="user-directory-list" id="account-directory-list">
              {shownUsers.map(renderUser)}
            </div>}
            {collapsible && <button type="button" className="user-directory-toggle" data-testid="account-directory-toggle"
              aria-expanded={directoryExpanded} aria-controls="account-directory-list"
              onClick={() => setDirectoryExpanded(!directoryExpanded)}>
              {directoryExpanded ? <><UpOutlined aria-hidden="true" />{` ${translate("Thu gọn")}`}</> :
                <><DownOutlined aria-hidden="true" />{` ${formatMessage("Hiện tất cả ({0})", [String(matchingUsers.length)])}`}</>}
            </button>}</>
          )}
        </section>

        {accountSection === "annotators" && <AnnotatorPerformancePanel />}

        <details className="hub-account-advanced" data-testid="accounts-advanced">
          <summary data-testid="accounts-advanced-toggle">{translate("Quản trị kỹ thuật")}</summary>
          <p>{translate("Công cụ quản trị nâng cao cho project, task và cấu hình CVAT. Quản lý tài khoản và quyền dataset tại trang này.")}</p>
          <Button href="/admin/" target="_blank" rel="noopener noreferrer" data-testid=
            "accounts-technical-admin">{translate("Mở quản trị kỹ thuật CVAT")}</Button>
        </details>

        <Modal title={created ? translate("Tài khoản đã tạo") : translate("Tạo tài khoản")} open={creating || created !== null}
          onCancel={() => setCreating(false)} closable={!busy && !created} maskClosable={!busy && !created}
          keyboard={!busy && !created}
          footer={null} width={800} getContainer={false}>
          {!created && <div className="admin-users-grid">
            <form className="user-create-card" onSubmit={handleCreate}>
              <div className="user-card-heading">
                <span className="user-card-step">01</span>
                <div>
                  <h2>{translate("Thông tin người dùng")}</h2>
                  <p>{translate("Chọn vai trò và thiết lập thông tin đăng nhập.")}</p>
                </div>
              </div>

              <label className="user-name-field">
                <span>{translate("Tên hiển thị")}</span>
                <input
                  data-testid="account-display-name" value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  placeholder={translate("Ví dụ: nguyen-van-a")}
                  autoComplete="off"
                  disabled={busy}
                  required
                />
                <small>{translate("Tên này phải duy nhất, kể cả so với tài khoản đã vô hiệu hoá.")}</small>
              </label>

              <label className="user-name-field"><span>{translate("Tên đăng nhập")}</span><input data-testid="account-username"
                value={username} onChange={(event) => setUsername(event.target.value)} autoComplete="off" required
                disabled={busy} /></label>
              <label className="user-name-field"><span>{translate("Email")}</span><input data-testid="account-email" type="email"
                value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="off" disabled={busy}
              /></label>
              <label className="user-name-field"><span>{translate("Mật khẩu ban đầu")}</span><input data-testid="account-password"
                type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete=
                  "new-password" minLength={8} required disabled={busy} /
              ><small>{translate("Dùng để đăng nhập trực tiếp vào CVAT và Dataset Hub.")}</small></label>
              <fieldset className="user-role-fieldset" disabled={busy}>
                <legend>{translate("Quyền hệ thống")}</legend>
                {[
                  { value: "annotator", name: translate("Annotator"), detail: translate("Chỉ vào CVAT, xem và gán nhãn các job được giao.") },
                  {
                    value: "user_hub",
                    name: translate("User Hub"),
                    detail:
                     translate("Quản lý dataset sở hữu hoặc được chia sẻ; có API key dùng CLI."),
                  },
                  {
                    value: "admin_hub",
                    name: translate("Admin Hub"),
                    detail:
                     translate("Quản trị toàn hệ thống, tạo tài khoản và phân công công việc."),
                  },
                ].map((option) => <label key={option.value} className={`user-role-option${role === option.value ?
                  " active" : ""}`}>
                  <input type="radio" name="system-role" data-testid={`account-role-${option.value}`} checked={
                    role === option.value} onChange={() => setRole(option.value)} />
                  <span className="user-role-copy"><strong>{option.name}</strong><small>{option.detail}</small></span>
                  <span className="user-role-check" aria-hidden="true"><Icon name="check" /></span>
                </label>)}
              </fieldset>

              {error && <div className="user-form-error" role="alert">{error}</div>}

              <div className="user-create-actions">
                <span>{role === "annotator" ? translate("Giao job trong tab Nhân sự sau khi tạo tài khoản.") :
                  translate("API token chỉ hiển thị một lần sau khi tạo.")}</span>
                <button
                  type="submit"
                  className="btn primary user-create-submit" data-testid="account-create-submit"
                  disabled={busy || displayName.trim() === ""}
                >
                  {busy ? translate("Đang tạo…") : translate("Tạo tài khoản")}
                  {!busy && <Icon name="arrow" />}
                </button>
              </div>
            </form>

          </div>}

          {created && (
            <section className="user-credential-card" aria-live="polite">
              <header className="user-credential-heading">
                <span className="user-success-icon"><Icon name="check" /></span>
                <div>
                  <h2>{translate("Tài khoản đã sẵn sàng")}</h2>
                  <p><strong>{created.display_name}</strong>{` ${translate("dùng chung một tài khoản đăng nhập.")}`}</p>
                </div>
                <span className={`user-role-badge${created.is_admin ? " admin" : ""}`}>
                  {created.is_annotator ? translate("Annotator") : created.is_admin ? translate("Admin Hub") : translate("User Hub")}
                </span>
              </header>

              <div className="user-identity-grid">
                <div><span>{translate("Tên hiển thị")}</span><strong>{created.display_name}</strong></div>
                <div><span>{translate("User ID")}</span><code>{created.user_id}</code></div>
              </div>

              {created.api_key && <div className="user-api-key-block">
                <div>
                  <span>{translate("API key · chỉ hiển thị lần này")}</span>
                  <Input.TextArea data-testid="account-created-api-key" aria-label={translate("API key tài khoản mới")} readOnly
                    value={created.api_key} autoSize />
                </div>
                <button type="button" className={`user-copy-button${copied ? " copied" : ""}`} onClick={handleCopy}>
                  <Icon name={copied ? "check" : "copy"} />
                  {copied ? translate("Đã sao chép") : translate("Sao chép key")}
                </button>
              </div>

              }
              {copyError && <div className="user-form-error" role="alert">{copyError}</div>}

              {!created.is_annotator && <section className="user-access-grant">
                <header className="user-access-grant-heading">
                  <span className="user-card-step">02</span>
                  <div>
                    <h3>{translate("Cấp quyền dataset")}</h3>
                    <p>{`${translate("Chọn những dataset mà")} `}<strong>{created.display_name}</strong>{` ${translate("được phép truy cập.")}`}</p>
                  </div>
                  {grantedDatasetIds.length > 0 && (
                    <span className="user-granted-count"><Icon name="check" />{` ${translate("Đã cấp")} `}{grantedDatasetIds.length}</span>
                  )}
                </header>

                {created.is_admin ? (
                  <div className="user-admin-global-access">
                    <Icon name="globe" />
                    <div><strong>{translate("Admin đã có quyền trên toàn bộ dataset")}</
                      strong><span>{translate("Không cần cấp quyền riêng cho từng dataset.")}</span></div>
                  </div>
                ) : (
                  <>
                    <div className="user-access-toolbar">
                      <label className="user-dataset-search">
                        <Icon name="search" />
                        <input value={datasetQuery} onChange={(event) => setDatasetQuery(event.target.value)}
                          placeholder={translate("Tìm theo tên hoặc slug dataset…")} />
                      </label>
                      <div className="user-grant-role" aria-label={translate("Quyền được cấp")}>
                        <button type="button" className={grantRole === "viewer" ? "active" : ""} onClick={() => setGrantRole("viewer")}>{translate("Chỉ xem")}</button>
                        <button type="button" className={grantRole === "editor" ? "active" : ""} onClick={() => setGrantRole("editor")}>{translate("Có thể sửa")}</button>
                      </div>
                    </div>

                    {datasetsError && <div className="user-form-error" role="alert">{datasetsError}</div>}
                    {datasetsLoading ? (
                      <ListSkeleton rows={3} height={38} label={translate("Đang tải danh sách dataset")} />
                    ) : availableDatasets.length === 0 ? (
                      <div className="user-dataset-picker-empty">
                        {grantedDatasetIds.length === datasets.length && datasets.length > 0 ?
                          translate("User đã được cấp tất cả dataset hiện có.") :
                          translate("Không tìm thấy dataset phù hợp.")}
                      </div>
                    ) : (
                      <div className="user-dataset-picker">
                        {availableDatasets.map((dataset) => {
                          const selected = selectedDatasetIds.includes(dataset.dataset_id);
                          return (
                            <label className={`user-dataset-option${selected ? " selected" : ""}`} key={
                              dataset.dataset_id}>
                              <input type="checkbox" checked={selected} onChange={() => toggleDataset(
                                dataset.dataset_id)} disabled={grantBusy} />
                              <span className="user-dataset-option-check"><Icon name="check" /></span>
                              <span className="user-dataset-option-copy">
                                <strong>{dataset.pretty_name}</strong>
                                <small>{dataset.slug} · {dataset.owner}</small>
                              </span>
                              <span className="user-dataset-assets">{dataset.n_assets.toLocaleString(intlLocale)}{` ${translate("ảnh")}`}</
                                span>
                            </label>
                          );
                        })}
                      </div>
                    )}

                    {grantError && <div className="user-form-error" role="alert">{grantError}</div>}

                    <div className="user-access-actions">
                      <span>{selectedDatasetIds.length > 0 ? formatMessage("Đã chọn {0} dataset", [String(selectedDatasetIds.length)]) :
                        translate("Chưa chọn dataset")}</span>
                      <button type="button" className="btn primary" onClick={() => { void handleGrantDatasets(); }}
                        disabled={grantBusy || selectedDatasetIds.length === 0}>
                        {grantBusy ? translate("Đang cấp quyền…") : formatMessage("Cấp quyền {0}", [String(grantRole === "viewer" ? "xem" : "sửa")])}
                        {!grantBusy && <Icon name="arrow" />}
                      </button>
                    </div>
                  </>
                )}
              </section>

              }
              {created.is_annotator &&
                 <Typography.Paragraph>{translate("Dùng tên đăng nhập và mật khẩu ban đầu, chọn CVAT · Gán nhãn. Admin giao job trong tab Nhân sự của dataset.")}</Typography.Paragraph>}
              <footer className="user-credential-footer">
                {created.api_key && <p><Icon name="lock" /
                >{` ${translate("Sau khi xác nhận, key này sẽ không còn hiển thị trong UI.")}`}</p>}
                <button type="button" className="btn primary" data-testid="account-created-done" onClick={
                  dismissCreatedUser}>{`${translate("Hoàn tất")} `}<Icon name="check" />
                </button>
              </footer>
            </section>
          )}
        </Modal>
        <Modal open={keyTarget !== null} title={formatMessage("API key · {0}", [String(keyTarget?.display_name ?? "")])} getContainer={false}
          closable={!keyBusy && !newKey} maskClosable={!keyBusy && !newKey} keyboard={!keyBusy && !newKey}
          onCancel={() => setKeyTarget(null)} footer={newKey ?
            <Button data-testid="account-api-key-done" type="primary" onClick={() => {
              setKeyTarget(null);
              setNewKey(null);
            }}>{translate("Tôi đã lưu key")}</Button> : <>
              <Button disabled={keyBusy} onClick={() => setKeyTarget(null)}>{translate("Huỷ")}</Button>
              <Button data-testid="account-api-key-confirm" type="primary" loading={keyBusy} onClick={() => {
                void regenerateKey();
              }}>{translate("Cấp key mới")}</Button>
            </>}>
          {newKey ? <>
            <Typography.Paragraph>{translate("Sao chép key vào biến DATASET_HUB_API_KEY để chạy CLI. Key chỉ hiển thị lần này.")}</
              Typography.Paragraph>
            <Input.TextArea data-testid="account-api-key-value" aria-label={translate("API key mới")} readOnly value={newKey}
              autoSize />
            <Typography.Paragraph copyable={{ text: newKey }} style={{ marginTop: 12 }}>{translate("Sao chép API key")}</
              Typography.Paragraph>
          </> : <Alert showIcon type="warning" message={translate("Key cũ sẽ hết hiệu lực ngay khi cấp key mới.")}
            description=
              {translate("Cập nhật key trong các CLI hoặc script đang dùng tài khoản này. Mật khẩu đăng nhập và quyền dataset được giữ nguyên.")} />}
          {keyError && <Alert type="error" showIcon message={keyError} />}
        </Modal>
      </main>
      {loginTarget && <SetupPasswordLoginModal user={loginTarget} onClose={() => setLoginTarget(null)} onSaved={
        () => { setLoginTarget(null); void refreshUsers(); }} />}
    </div>
  );
}
