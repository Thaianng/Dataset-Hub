import { Link } from "react-router-dom";
import { useCurrentUser } from "../api/useCurrentUser";

export default function Header() {
  const user = useCurrentUser();
  return (
    <header className="topbar detail-topbar">
      <Link to="/datasets" className="brand">
        <span className="brandmark" />
        Dataset Hub
      </Link>
      <div className="spacer" />
      <Link className="toplink active" to="/datasets">Kho dữ liệu</Link>
      {user?.is_admin && <Link className="toplink" to="/admin/prelabel">Prelabel</Link>}
      {user?.is_admin && <Link className="toplink" to="/admin/users">Users</Link>}
      <Link className="btn primary detail-create" to="/datasets/new">+ Tạo dataset</Link>
      <div className="avatar">DH</div>
    </header>
  );
}
