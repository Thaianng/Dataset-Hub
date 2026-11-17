import { translate } from "i18n";
import { Form, Input } from "antd";

export default function PartnerAccountFields(): JSX.Element {
  return <>
    <Form.Item name="display_name" label={translate("Họ và tên")} rules={[{ required: true }]}><Input data-testid="partner-account-name" autoComplete="off" /></Form.Item>
    <Form.Item name="username" label={translate("Tên đăng nhập")} rules={[{ required: true }]}><Input data-testid="partner-account-username" autoComplete="off" /></Form.Item>
    <Form.Item name="email" label={translate("Email")} rules={[{ type: "email" }]}><Input data-testid="partner-account-email" autoComplete="off" /></Form.Item>
    <Form.Item name="password" label={translate("Mật khẩu ban đầu")} rules={[{ required: true }]}><Input.Password data-testid="partner-account-password" autoComplete="new-password" /></Form.Item>
  </>;
}
