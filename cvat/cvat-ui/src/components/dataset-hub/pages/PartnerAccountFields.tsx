import { Form, Input } from "antd";

export default function PartnerAccountFields(): JSX.Element {
  return <>
    <Form.Item name="display_name" label="Họ và tên" rules={[{ required: true }]}><Input data-testid="partner-account-name" autoComplete="off" /></Form.Item>
    <Form.Item name="username" label="Tên đăng nhập" rules={[{ required: true }]}><Input data-testid="partner-account-username" autoComplete="off" /></Form.Item>
    <Form.Item name="email" label="Email" rules={[{ type: "email" }]}><Input data-testid="partner-account-email" autoComplete="off" /></Form.Item>
    <Form.Item name="password" label="Mật khẩu ban đầu" rules={[{ required: true }]}><Input.Password data-testid="partner-account-password" autoComplete="new-password" /></Form.Item>
  </>;
}
