import { translate } from "i18n";
import {
  Avatar, Button, Dropdown, Layout, Menu, Space, Typography,
} from "antd";
import {
  DatabaseOutlined, LogoutOutlined, PlusOutlined, SwapOutlined, UserOutlined,
} from "@ant-design/icons";
import { Link, useLocation } from "react-router-dom";
import { useCurrentUser } from "../api/useCurrentUser";

export default function Header(): React.JSX.Element {
  const user = useCurrentUser();
  const { pathname } = useLocation();
  const links = [
    { key: "/datasets", label: <Link to="/datasets">{translate("Kho dữ liệu")}</Link> },
    { key: "/datasets/trash", label: <Link to="/datasets/trash">{translate("Thùng rác")}</Link> },
    ...(user?.is_admin ? [
      { key: "/admin/users", label: <Link to="/admin/users">{translate("Tài khoản")}</Link> },
      { key: "/admin/audit", label: <Link to="/admin/audit">{translate("Nhật ký")}</Link> },
    ] : []),
  ];
  const active = [...links].reverse().find((item) => pathname.startsWith(item.key));
  return (
    <Layout.Header style={{
      display: "flex", alignItems: "center", gap: 24, padding: "0 24px", background: "white", height: 64, borderBottom: "1px solid #f0f0f0",
    }}>
      <Link to="/datasets"><Space><DatabaseOutlined /><Typography.Text strong>Dataset Hub</Typography.Text></Space></Link>
      <Menu mode="horizontal" selectedKeys={active ? [active.key] : []} items={links} style={{ flex: 1, minWidth: 0 }} />
      <Button href="/datasets/new" type="primary" icon={<PlusOutlined />} data-testid="hub-create-dataset">{translate("Tạo dataset")}</Button>
      <Dropdown menu={{
        items: [
          { key: "profile", label: <a href="/profile">{translate("Hồ sơ & mật khẩu")}</a> },
          { key: "switch-account", icon: <SwapOutlined />, label: <a href="/auth/logout?mode=switch&next=%2Fdatasets" data-testid="switch-account">{translate("Đổi tài khoản")}</a> },
          { key: "logout", icon: <LogoutOutlined />, label: <a href="/auth/logout?next=%2Fdatasets" data-testid="logout-all">{translate("Đăng xuất")}</a> },
        ],
      }}>
        <Space style={{ cursor: "pointer" }}><Avatar icon={<UserOutlined />} /><Typography.Text>{user?.display_name}</Typography.Text></Space>
      </Dropdown>
    </Layout.Header>
  );
}
