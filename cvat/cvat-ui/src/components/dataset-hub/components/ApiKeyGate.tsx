import { translate } from "i18n";
import { useEffect, useState, type ReactNode } from "react";
import {
  Alert, Button, Card, Form, Input, Spin, Typography,
} from "antd";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, csrfToken } from "../api/client";
import { useCurrentUserQuery } from "../api/useCurrentUser";

/** CVAT owns sessions; an existing Hub token links accounts once. */
export default function ApiKeyGate({ children }: { children: ReactNode }): React.JSX.Element {
  const identity = useCurrentUserQuery();
  const client = useQueryClient();
  const linkRequired = identity.error instanceof ApiError && identity.error.status === 403;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (identity.isError) {
      client.removeQueries({ predicate: (query) => query.queryKey[0] !== "current-user" });
      if (identity.error instanceof ApiError && identity.error.status === 401) {
        window.location.assign("/auth/login?next=/datasets");
      }
    }
  }, [identity.isError, identity.error, client]);

  useEffect(() => {
    if (identity.data) {
      client.removeQueries({
        predicate: (query) => ["dataset", "hub"].includes(String(query.queryKey[0])) &&
        query.queryKey[1] !== identity.data.user_id,
      });
    }
  }, [identity.data?.user_id, client]);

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
      await identity.refetch({ throwOnError: true });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  if (identity.isSuccess) return <div key={identity.data.user_id} style={{ display: "contents" }}>{children}</div>;
  return (
    <div style={{
      minHeight: "100vh", display: "grid", placeItems: "center", background: "#f0f2f5",
    }}>
      <Card title="Dataset Hub" style={{ width: 440, maxWidth: "95vw" }}>
        {(busy || identity.isFetching) && <Spin />}
        {identity.isError && !linkRequired && <Alert type="error" message={identity.error.message} showIcon />}
        {error && <Alert type="error" message={error} showIcon />}
        {linkRequired && <>
          <Typography.Paragraph>{translate("Liên kết tài khoản Hub hiện có bằng API token. Token và quyền dataset của bạn được giữ nguyên. Nếu chưa có tài khoản Hub, hãy liên hệ admin.")}</Typography.Paragraph>
          <Form onFinish={linkAccount} layout="vertical">
            <Form.Item name="apiKey" label={translate("API token hiện có")} rules={[{ required: true }]}>
              <Input.Password autoComplete="off" data-testid="hub-link-api-token" />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={busy} data-testid=
              "hub-link-submit">{translate("Liên kết tài khoản")}</Button>
          </Form>
        </>}
      </Card>
    </div>
  );
}
