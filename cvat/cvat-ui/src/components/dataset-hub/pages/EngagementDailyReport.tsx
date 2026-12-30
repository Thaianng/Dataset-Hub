import { useEffect, useState } from "react";
import {
  Alert, Button, Input, Modal, Select, Skeleton, Switch,
} from "antd";
import { formatMessage, translate } from "i18n";
import {
  getDailyReport, previewDailyReport, saveDailyReport, sendDailyReport,
  type DailyReportSettings, type DatasetEngagement,
} from "../api/client";

/** Hub admins choose who receives the engagement's end-of-day labeling report. */
export default function EngagementDailyReport({ item }: { item: DatasetEngagement }): JSX.Element {
  const [settings, setSettings] = useState<DailyReportSettings | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [sendAt, setSendAt] = useState("18:00");
  const [recipients, setRecipients] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ subject: string; html: string } | null>(null);

  function apply(loaded: DailyReportSettings): void {
    setSettings(loaded);
    setEnabled(loaded.enabled);
    setSendAt(loaded.send_at);
    setRecipients(loaded.recipient_ids);
  }

  useEffect(() => {
    const controller = new AbortController();
    getDailyReport(item.id, controller.signal).then(apply).catch((failure) => {
      if (!controller.signal.aborted) setError(String(failure));
    });
    return () => controller.abort();
  }, [item.id]);

  async function run(action: () => Promise<void>): Promise<void> {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
    } catch (failure) {
      setError(String(failure));
    } finally {
      setBusy(false);
    }
  }

  if (settings === null) {
    return error ? <Alert type="error" showIcon message={error} /> : <Skeleton active />;
  }
  const saved = settings.enabled === enabled && settings.send_at === sendAt &&
    settings.recipient_ids.join(",") === [...recipients].sort((left, right) => left - right).join(",");
  const options = settings.candidates.map((person) => ({
    value: person.id,
    label: person.email ? `${person.username} · ${person.email}` : `${person.username} · ${translate("chưa có email")}`,
    disabled: !person.email,
  }));

  return <div className="partner-quota" data-testid={`engagement-daily-report-${item.id}`}>
    <section>
      <h3>{translate("Báo cáo gán nhãn cuối ngày")}</h3>
      <p>{translate("Gửi email tổng hợp số trang đã gán nhãn, đối tác đã duyệt, bị từ chối và số annotator đã hoạt động, kèm tỉ lệ %. Giờ gửi tính theo giờ Việt Nam.")}</p>
      {!settings.mail_configured && <Alert type="warning" showIcon
        message={translate("Server chưa cấu hình gửi mail (SMTP_HOST, MAIL_FROM). Báo cáo chưa gửi được.")} />}
      {settings.last_error && <Alert type="error" showIcon message={translate("Lần gửi gần nhất bị lỗi")}
        description={settings.last_error} />}
      {error && <Alert type="error" showIcon message={error} />}
      {notice && <Alert type="success" showIcon message={notice} />}
      <div className="partner-daily-report-form">
        <label>
          <Switch checked={enabled} onChange={setEnabled} disabled={busy}
            data-testid="daily-report-enabled" />
          {` ${translate("Tự động gửi mỗi ngày")}`}
        </label>
        <label>
          <span>{translate("Giờ gửi")}</span>
          <Input type="time" value={sendAt} onChange={(event) => setSendAt(event.target.value)}
            disabled={busy} style={{ width: 140 }} data-testid="daily-report-time" />
        </label>
        <label>
          <span>{translate("Người nhận")}</span>
          <Select mode="multiple" showSearch optionFilterProp="label" value={recipients} options={options}
            onChange={setRecipients} disabled={busy} placeholder={translate("Chọn tài khoản nhận báo cáo")}
            style={{ width: "100%" }} data-testid="daily-report-recipients" />
          <small>{translate("Tài khoản chưa có email không chọn được; thêm email ở trang Tài khoản → Sửa.")}</small>
        </label>
      </div>
      <p>
        {settings.last_sent_on ? formatMessage("Đã gửi tự động gần nhất: {0}", [
          settings.last_sent_on.split("-").reverse().join("/")]) : translate("Chưa gửi tự động lần nào.")}
      </p>
      <div className="partner-daily-report-actions">
        <Button type="primary" loading={busy} disabled={saved || !/^\d{2}:\d{2}$/.test(sendAt)}
          data-testid="daily-report-save" onClick={() => run(async () => {
            apply(await saveDailyReport(item.id, { enabled, send_at: sendAt, recipient_ids: recipients }));
            setNotice(translate("Đã lưu cấu hình báo cáo"));
          })}>{translate("Lưu")}</Button>
        <Button disabled={busy} data-testid="daily-report-preview" onClick={() => run(async () => {
          setPreview(await previewDailyReport(item.id));
        })}>{translate("Xem trước nội dung")}</Button>
        <Button disabled={busy || !saved || settings.recipient_ids.length === 0 || !settings.mail_configured}
          data-testid="daily-report-send" onClick={() => Modal.confirm({
            title: translate("Gửi báo cáo ngay?"),
            content: formatMessage("Gửi báo cáo hiện tại tới {0} người nhận đã lưu. Lịch gửi tự động hôm nay vẫn giữ nguyên.",
              [String(settings.recipient_ids.length)]),
            onOk: () => run(async () => {
              const sent = await sendDailyReport(item.id);
              setNotice(formatMessage("Đã gửi tới {0}", [sent.recipients.join(", ")]));
            }),
          })}>{translate("Gửi thử ngay")}</Button>
      </div>
    </section>
    <Modal open={preview !== null} title={preview?.subject} footer={null} width={720}
      onCancel={() => setPreview(null)}>
      {preview && <iframe title={preview.subject} srcDoc={preview.html} sandbox=""
        style={{ width: "100%", height: 520, border: 0 }} />}
    </Modal>
  </div>;
}
