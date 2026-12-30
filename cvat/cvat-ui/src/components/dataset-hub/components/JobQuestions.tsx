// Side bar panel of the annotation page: ask about the image on screen, read the answers.
import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import {
  Alert, Button, Input, Tag,
} from "antd";
import { AimOutlined, CloseOutlined } from "@ant-design/icons";
import { Canvas } from "cvat-canvas-wrapper";
import { type ObjectState, ShapeType } from "cvat-core-wrapper";
import { changeFrameAsync, updateActiveControl } from "actions/annotation-actions";
import { reviewActions } from "actions/review-actions";
import { ActiveControl, type CombinedState } from "reducers";
import { askQuestion, type Question } from "../api/client";
import QuestionThread, { QUESTION_LENGTH } from "./QuestionThread";
import useJobQuestions from "./useJobQuestions";

/** Box around the selected object, so a question about it needs no drawing. */
function objectBox(state: ObjectState | undefined): number[] {
  if (!state?.points || !state.shapeType || state.rotation ||
    ![ShapeType.RECTANGLE, ShapeType.POLYGON, ShapeType.POLYLINE].includes(state.shapeType)) return [];
  const xs = state.points.filter((_, index) => index % 2 === 0);
  const ys = state.points.filter((_, index) => index % 2 === 1);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

function Composer({ jobId, frame, onAsked }: {
  jobId: number; frame: number; onAsked: () => Promise<unknown>;
}): JSX.Element {
  const dispatch = useDispatch();
  const canvas = useSelector((state: CombinedState) => state.annotation.canvas.instance);
  const ready = useSelector((state: CombinedState) => state.annotation.canvas.ready);
  const drawing = useSelector((state: CombinedState) => (
    state.annotation.canvas.activeControl === ActiveControl.ASK_QUESTION));
  const draft = useSelector((state: CombinedState) => state.review.question.draft);
  const selected = useSelector((state: CombinedState) => {
    const { activatedStateID, states } = state.annotation.annotations;
    return states.find((entry) => entry.clientID === activatedStateID);
  });
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const position = draft ?? objectBox(selected);
  const region = draft ? translate("Vùng đã khoanh") : selected?.label.name;

  function draw(): void {
    if (!(canvas instanceof Canvas)) return;
    canvas.cancel();
    if (drawing) return;
    canvas.selectRegion(true);
    dispatch(updateActiveControl(ActiveControl.ASK_QUESTION));
  }
  async function send(): Promise<void> {
    setBusy(true); setError(null);
    try {
      await askQuestion(jobId, {
        frame, position, label: draft ? "" : selected?.label.name ?? "", body: text.trim(),
      });
      setText("");
      dispatch(reviewActions.setQuestionRegion({ draft: null }));
      await onAsked();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally { setBusy(false); }
  }

  return <form className="hub-question-composer" onSubmit={(event) => { event.preventDefault(); void send(); }}>
    <Input.TextArea autoSize={{ minRows: 2, maxRows: 8 }} maxLength={QUESTION_LENGTH} value={text}
      placeholder={translate("Hỏi về ảnh này…")} aria-label={translate("Nội dung câu hỏi")}
      data-testid="question-text" onChange={(event) => setText(event.target.value)} />
    {region && <Tag className="hub-question-region" color={draft ? "red" : undefined} closable={!!draft}
      closeIcon={draft ? <CloseOutlined aria-label={translate("Bỏ vùng đã khoanh")} /> : null} data-testid="question-region"
      onClose={() => dispatch(reviewActions.setQuestionRegion({ draft: null }))}>{region}</Tag>}
    {error && <Alert type="error" showIcon message={error} />}
    <footer>
      <Button size="small" icon={<AimOutlined />} type={drawing ? "primary" : "default"} ghost={drawing}
        disabled={!ready} data-testid="question-draw" onClick={draw}>
        {translate(drawing ? "Kéo trên ảnh…" : "Khoanh vùng")}</Button>
      <Button size="small" type="primary" htmlType="submit" loading={busy} disabled={!text.trim()}
        data-testid="question-send">{translate("Gửi")}</Button>
    </footer>
  </form>;
}

export default function JobQuestions(): JSX.Element | null {
  const dispatch = useDispatch();
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const { data, error, refetch } = useJobQuestions();
  const [focused, setFocused] = useState<number | null>(null);
  const shown = data?.items.find((question) => question.id === focused && question.frame === frame)?.position ?? null;

  // A region drawn on one image means nothing on the next.
  useEffect(() => { dispatch(reviewActions.setQuestionRegion({ draft: null })); }, [frame]);
  useEffect(() => {
    dispatch(reviewActions.setQuestionRegion({ shown: shown?.length ? shown : null }));
  }, [shown?.join(",")]);
  useEffect(() => () => { dispatch(reviewActions.setQuestionRegion({ draft: null, shown: null })); }, []);

  if (!job) return null;
  if (!data) return error ? <Alert type="error" showIcon message={String(error)} /> : null;
  const here = data.items.filter((question) => question.frame === frame);
  const elsewhere = data.items.filter((question) => question.frame !== frame);

  function open(question: Question): void {
    setFocused(question.id);
    if (question.frame !== frame) dispatch(changeFrameAsync(question.frame));
  }
  function own(question: Question): JSX.Element {
    return <QuestionThread key={question.id} question={question} canReply canAnswer={data!.can_answer}
      onChange={refetch}
      context={<button type="button" className="hub-question-link" data-testid={`question-open-${question.id}`}
        aria-pressed={focused === question.id} onClick={() => open(question)}>
        {formatMessage("Ảnh {0}", [String(question.frame)])}{question.position.length > 0 && <AimOutlined aria-hidden="true" />}
      </button>} />;
  }

  return <div className="hub-questions" data-testid="job-questions">
    <Composer jobId={job.id} frame={frame} onAsked={refetch} />
    {here.length > 0 && <section>{here.map(own)}</section>}
    {elsewhere.length > 0 && <section>
      <h4>{translate("Ảnh khác")}</h4>
      {elsewhere.map(own)}
    </section>}
    {data.shared.length > 0 && <section data-testid="shared-questions">
      <h4>{translate("Giải đáp chung")}</h4>
      {data.shared.map((question) => <QuestionThread key={question.id} question={question} canReply={false}
        canAnswer={false} onChange={refetch} context={null} />)}
    </section>}
  </div>;
}
