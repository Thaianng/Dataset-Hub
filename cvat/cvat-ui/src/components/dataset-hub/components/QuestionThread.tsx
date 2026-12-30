import { translate } from "i18n";
import { intlLocale } from "i18n/language";
import { useState } from "react";
import {
  Alert, Button, Input, Switch, Tag,
} from "antd";
import { replyQuestion, updateQuestion, type Question } from "../api/client";
import "../../../styles/hub-questions.css";

export const QUESTION_LENGTH = 2000;

function moment(value: string): string {
  return new Date(value).toLocaleString(intlLocale, {
    timeZone: "Asia/Ho_Chi_Minh", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

/** One question with its replies. `context` is the line that says where the question is, different on each page. */
export default function QuestionThread({
  question, context, canReply, canAnswer, onChange,
}: {
  question: Question; context: React.ReactNode; canReply: boolean; canAnswer: boolean; onChange: () => Promise<unknown>;
}): JSX.Element {
  const [reply, setReply] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const answered = question.messages.some((message) => message.staff);

  async function run(action: () => Promise<unknown>): Promise<void> {
    setBusy(true); setError(null);
    try {
      await action();
      await onChange();
      setReply(null);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally { setBusy(false); }
  }
  const send = (): void => { void run(() => replyQuestion(question.id, reply!.trim())); };

  return <article className="hub-question" data-testid={`question-${question.id}`} data-answered={question.answered}>
    <header>
      {!question.answered && <Tag color="warning">{translate("Chờ trả lời")}</Tag>}
      {context && <span className="hub-question-context">{context}</span>}
      {question.label && <Tag>{question.label}</Tag>}
    </header>
    <ol>{question.messages.map((message) => <li key={message.id} data-staff={message.staff}>
      <p>{message.body}</p>
      <small>{message.author ?? translate("Người gán nhãn")} · {moment(message.created_at)}</small>
    </li>)}</ol>
    {error && <Alert type="error" showIcon message={error} />}
    {canReply && (reply === null ? <footer>
      <Button size="small" type={canAnswer && !question.answered ? "primary" : "default"} disabled={busy}
        data-testid={`question-reply-${question.id}`} onClick={() => setReply("")}>
        {translate(canAnswer && !question.answered ? "Trả lời" : "Viết thêm")}</Button>
      {canAnswer && !question.answered && answered && <Button size="small" disabled={busy}
        title={translate("Đánh dấu đã trả lời")}
        data-testid={`question-close-${question.id}`}
        onClick={() => { void run(() => updateQuestion(question.id, { answered: true })); }}>
        {translate("Xong")}</Button>}
      {canAnswer && answered && <label className="hub-question-share" title={translate("Cho mọi người gán bộ này xem")}>
        <Switch size="small" checked={question.shared} disabled={busy} data-testid={`question-share-${question.id}`}
          onChange={(shared) => { void run(() => updateQuestion(question.id, { shared })); }} />
        {translate("Dùng chung")}</label>}
    </footer> : <form onSubmit={(event) => { event.preventDefault(); send(); }}>
      <Input.TextArea autoFocus autoSize={{ minRows: 2, maxRows: 8 }} maxLength={QUESTION_LENGTH} value={reply}
        aria-label={translate("Nội dung trả lời")} data-testid={`question-reply-text-${question.id}`}
        onChange={(event) => setReply(event.target.value)} />
      <footer>
        <Button size="small" type="primary" htmlType="submit" loading={busy} disabled={!reply.trim()}
          data-testid={`question-reply-send-${question.id}`}>{translate("Gửi")}</Button>
        <Button size="small" disabled={busy} onClick={() => setReply(null)}>{translate("Hủy")}</Button>
      </footer>
    </form>)}
  </article>;
}
