import { translate } from "i18n";
import { Alert, Typography } from "antd";
import { ApiError, errorHelp } from "../api/errors";
import "./operation-error.css";

export default function OperationError({
  title, error, context, testId,
}: {
  title: string; error: Error | string; context: string; testId: string;
}): React.JSX.Element {
  const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : error;
  const help = errorHelp(detail, error instanceof ApiError ? error.status : null);
  const diagnostic = [context, error instanceof ApiError ? `HTTP ${error.status}` : "", detail].filter(Boolean).join("\n");
  return <Alert type="error" showIcon className="hub-operation-error" data-testid={testId} message={title}
    description={<div>
      <strong>{help.title}</strong>
      <p>{help.action}</p>
      <details data-testid={`${testId}-details`}><summary>{translate("Chi tiết lỗi")}</summary>
        <Typography.Paragraph copyable={{ text: diagnostic }} className="hub-operation-diagnostic">
          <pre>{diagnostic}</pre>
        </Typography.Paragraph>
      </details>
      <a href="/docs/guide#troubleshooting" data-testid={`${testId}-help`}>{translate("Xem hướng dẫn xử lý lỗi")}</a>
    </div>} />;
}
