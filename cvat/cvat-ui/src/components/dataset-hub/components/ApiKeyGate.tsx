import { useEffect, useState, type ReactNode } from "react";
import { Alert, Button, Card, Form, Input, Spin, Typography } from "antd";
import { ApiError, csrfToken, getCurrentUser } from "../api/client";

/** CVAT owns sessions; an existing Hub token links accounts once. */
export default function ApiKeyGate({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [linkRequired, setLinkRequired] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);

  useEffect(() => {
    getCurrentUser().then(() => setReady(true)).catch((reason: Error) => {
      if (reason instanceof ApiError && reason.status === 401) {
        window.location.assign("/auth/login?next=/datasets");
      } else if (reason instanceof ApiError && reason.status === 403) {
        setLinkRequired(true);
      } else {
        setError(reason.message);
      }
    }).finally(() => setBusy(false));
  }, []);

  async function linkAccount(values: { apiKey: string }): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/dataset-hub/v1/me/cvat-link", {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-API-Key": values.apiKey, "X-CSRFToken": csrfToken() },
      });
      if (!response.ok) throw new ApiError(response.status, await response.text());
      await getCurrentUser();
      setReady(true);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  if (ready) return <>{children}</>;
  return (
    <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", background: "#f0f2f5" }}>
      <Card title="Dataset Hub" style={{ width: 440, maxWidth: "95vw" }}>
        {busy && <Spin />}
        {error && <Alert type="error" message={error} showIcon />}
        {linkRequired && <>
          <Typography.Paragraph>Liên kết tài khoản Hub hiện có bằng API token. Token và quyền dataset của bạn được giữ nguyên. Nếu chưa có tài khoản Hub, hãy liên hệ admin.</Typography.Paragraph>
          <Form onFinish={linkAccount} layout="vertical">
            <Form.Item name="apiKey" label="API token hiện có" rules={[{ required: true }]}>
              <Input.Password autoComplete="off" data-testid="hub-link-api-token" />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={busy} data-testid="hub-link-submit">Liên kết tài khoản</Button>
          </Form>
        </>}
      </Card>
    </div>
  );
}
