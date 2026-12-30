// Every question the viewer may answer, with the part of the image it is about.
import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import {
  Alert, Empty, Pagination, Segmented, Select, Spin,
} from "antd";
import {
  keepPreviousData, useQuery, useQueryClient, type UseQueryResult,
} from "@tanstack/react-query";
import {
  getQuestions, QUESTION_PAGE, type Question, type QuestionPage, type QuestionState,
} from "../api/client";
import QuestionThread from "../components/QuestionThread";

const MARGIN = 60;

export function useQuestions(state: QuestionState, dataset: string | null, page: number): UseQueryResult<QuestionPage> {
  return useQuery({
    queryKey: ["questions", state, dataset, page],
    queryFn: ({ signal }) => getQuestions(state, dataset, page, signal),
    placeholderData: keepPreviousData,
    refetchInterval: 60000,
  });
}

/** How many questions wait for an answer, for the tab that opens the desk. */
export function QuestionCount(): JSX.Element | null {
  const { data } = useQuestions("waiting", null, 1);
  return data?.waiting ? <span data-testid="questions-waiting">{data.waiting}</span> : null;
}

function imageLink(question: Question): string {
  return `/tasks/${question.task_id}/jobs/${question.job_id}?frame=${question.frame}&panel=questions`;
}

/** The region in question with some surroundings, or the whole image when no region was drawn. */
function QuestionImage({ question }: { question: Question }): JSX.Element {
  const url = `/api/jobs/${question.job_id}/data?type=frame&quality=compressed&number=${question.frame}`;
  const [size, setSize] = useState<{ width: number; height: number } | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const image = new Image();
    image.onload = () => setSize({ width: image.naturalWidth, height: image.naturalHeight });
    image.onerror = () => setFailed(true);
    image.src = url;
    return () => { image.onload = null; image.onerror = null; };
  }, [url]);
  if (failed) return <span className="hub-question-image-note">{translate("Không tải được ảnh")}</span>;
  if (!size) return <Spin size="small" />;
  const xs = question.position.filter((_, index) => index % 2 === 0);
  const ys = question.position.filter((_, index) => index % 2 === 1);
  const box = xs.length ? {
    left: Math.min(...xs), top: Math.min(...ys), right: Math.max(...xs), bottom: Math.max(...ys),
  } : null;
  const left = box ? Math.max(0, box.left - MARGIN) : 0;
  const top = box ? Math.max(0, box.top - MARGIN) : 0;
  const right = box ? Math.min(size.width, box.right + MARGIN) : size.width;
  const bottom = box ? Math.min(size.height, box.bottom + MARGIN) : size.height;
  return <svg viewBox={`${left} ${top} ${right - left} ${bottom - top}`} role="img"
    aria-label={formatMessage("Ảnh {0} của job #{1}", [String(question.frame), String(question.job_id)])}>
    <image href={url} width={size.width} height={size.height} />
    {box && <rect x={box.left} y={box.top} width={box.right - box.left} height={box.bottom - box.top} />}
  </svg>;
}

export default function QuestionDesk(): JSX.Element {
  const client = useQueryClient();
  const [state, setState] = useState<QuestionState>("waiting");
  const [dataset, setDataset] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const query = useQuestions(state, dataset, page);
  const { data } = query;
  // Answering the last question of a page leaves that page empty.
  useEffect(() => { if (data && !data.items.length && page > 1) setPage(1); }, [data, page]);
  const refresh = (): Promise<unknown> => client.invalidateQueries({ queryKey: ["questions"] });

  return <section className="hub-question-desk" data-testid="question-desk">
    <div className="hub-question-filters">
      <Segmented<QuestionState> value={state} data-testid="question-state"
        onChange={(value) => { setState(value); setPage(1); }} options={[
          { value: "waiting", label: formatMessage("Chờ trả lời ({0})", [String(data?.waiting ?? 0)]) },
          { value: "answered", label: translate("Đã trả lời") },
          { value: "shared", label: translate("Dùng chung") },
        ]} />
      <Select aria-label={translate("Bộ dữ liệu")} data-testid="question-dataset" value={dataset ?? ""} showSearch
        optionFilterProp="label" onChange={(value) => { setDataset(value || null); setPage(1); }} options={[
          { value: "", label: translate("Tất cả bộ dữ liệu") },
          ...(data?.datasets ?? []).map((entry) => ({ value: entry.id, label: `${entry.name} (${entry.waiting})` })),
        ]} />
    </div>
    {query.error && <Alert type="error" showIcon message={String(query.error)} />}
    {query.isLoading && <Spin />}
    {data && !data.items.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
      description={translate(state === "waiting" ? "Không có câu hỏi nào đang chờ" : "Không có kết quả")} />}
    {data?.items.map((question) => <div className="hub-question-row" key={question.id}>
      <a className="hub-question-image" href={imageLink(question)} target="_blank" rel="noreferrer">
        <QuestionImage question={question} /></a>
      <QuestionThread question={question} canReply canAnswer onChange={refresh}
        context={<a href={imageLink(question)} target="_blank" rel="noreferrer">
          {[question.dataset_name, formatMessage("Job #{0}", [String(question.job_id)]),
            formatMessage("Ảnh {0}", [String(question.frame)])].filter(Boolean).join(" · ")}</a>} />
    </div>)}
    {data && data.total > QUESTION_PAGE && <Pagination current={page} pageSize={QUESTION_PAGE} total={data.total}
      showSizeChanger={false} onChange={setPage} />}
  </section>;
}
