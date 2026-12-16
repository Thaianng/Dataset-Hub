// Emails acceptance pool members how to work the desk and how to review labels with Claude through MCP.
import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import {
  Alert, Button, Checkbox, Modal, Space, Tag,
} from "antd";
import { EyeOutlined, MailOutlined } from "@ant-design/icons";
import {
  previewAcceptanceGuide, sendAcceptanceGuide,
  type AcceptanceDesk, type AcceptanceGuidePreview, type AcceptanceGuideSent,
} from "../api/client";

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export default function AcceptanceGuideMail({ desk, open, onClose }: {
  desk: AcceptanceDesk; open: boolean; onClose: () => void;
}): JSX.Element {
  const reachable = desk.reviewers.filter((reviewer) => reviewer.has_email).map((reviewer) => reviewer.id);
  const [chosen, setChosen] = useState<number[]>(reachable);
  const [preview, setPreview] = useState<AcceptanceGuidePreview | null>(null);
  const [result, setResult] = useState<AcceptanceGuideSent | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"preview" | "send" | null>(null);

  useEffect(() => {
    if (open) {
      setChosen(reachable);
      setPreview(null);
      setResult(null);
      setError(null);
    }
  }, [open]);

  async function run<T>(key: "preview" | "send", action: () => Promise<T>): Promise<T | undefined> {
    setBusy(key);
    setError(null);
    try {
      return await action();
    } catch (failure) {
      setError(errorText(failure));
      return undefined;
    } finally {
      setBusy(null);
    }
  }

  const done = result !== null && result.failed.length === 0;
  return <Modal open={open} width={720} rootClassName="dataset-hub-page"
    title={translate("Gửi hướng dẫn nghiệm thu qua email")} onCancel={onClose}
    footer={done ? <Button type="primary" onClick={onClose}>{translate("Đóng")}</Button> : <Space>
      <Button icon={<EyeOutlined />} disabled={!chosen.length || busy !== null} loading={busy === "preview"}
        onClick={() => {
          void run("preview", () => previewAcceptanceGuide(desk.engagement_id, chosen)).then((value) => value && setPreview(value));
        }}>{translate("Xem trước")}</Button>
      <Button type="primary" icon={<MailOutlined />} disabled={!desk.mail_ready || !chosen.length || busy !== null}
        loading={busy === "send"} onClick={() => {
          void run("send", () => sendAcceptanceGuide(desk.engagement_id, chosen)).then((value) => value && setResult(value));
        }}>{formatMessage("Gửi cho {0} người", [String(chosen.length)])}</Button>
    </Space>}>
    <div className="acceptance-guide">
      <p className="acceptance-muted">{translate(
        "Mỗi người nhận một email riêng: cách nghiệm thu trên Hub, số job họ đang giữ, và cách cài MCP để nhờ Claude review nhãn. Email không chứa API key.",
      )}</p>
      {!desk.mail_ready && <Alert type="warning" showIcon
        message={translate("Máy chủ chưa cấu hình gửi mail (SMTP_HOST, MAIL_FROM). Chỉ xem trước được.")} />}
      <Checkbox.Group className="acceptance-guide-people" value={chosen}
        onChange={(values) => { setChosen(values.map(Number)); setPreview(null); }}
        aria-label={translate("Người nhận")}>
        {desk.reviewers.map((reviewer) => <Checkbox key={reviewer.id} value={reviewer.id}
          disabled={!reviewer.has_email}>
          <span className="acceptance-guide-name">{reviewer.name}</span>
          {!reviewer.has_email && <Tag>{translate("Chưa có email")}</Tag>}
        </Checkbox>)}
      </Checkbox.Group>
      <p className="acceptance-muted">{translate(
        "Mỗi người nhận tính 1 email vào hạn mức gửi mail hằng ngày của Hub. Thêm email cho người còn thiếu ở trang Tài khoản.",
      )}</p>
      {error && <Alert type="error" showIcon message={error} />}
      {result && <Alert type={result.failed.length ? "warning" : "success"} showIcon
        message={formatMessage("Đã gửi {0} email", [String(result.sent.length)])}
        description={result.failed.length > 0 && <ul className="acceptance-errors">
          {result.failed.map((item) => <li key={item.id}>{`${item.name}: ${item.error}`}</li>)}</ul>} />}
      {preview && <figure className="acceptance-guide-preview">
        <figcaption>{preview.subject}</figcaption>
        <iframe title={translate("Xem trước email")} sandbox="" srcDoc={preview.html} />
      </figure>}
    </div>
  </Modal>;
}
