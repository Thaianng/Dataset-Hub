import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { listTasks } from "../../api/client";
import { useCurrentUser } from "../../api/useCurrentUser";
import TaskIllustration from "../../components/TaskIllustration";
import { toggle } from "../../vocab";
import "../../components/task-cards.css";

export default function DatasetTaskPicker({ selected, onChange, disabled }: {
  selected: string[]; onChange: (tasks: string[]) => void; disabled: boolean;
}): JSX.Element {
  const user = useCurrentUser();
  const [search, setSearch] = useState("");
  const tasks = useQuery({
    queryKey: ["hub", user?.user_id, "tasks"],
    queryFn: listTasks,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const needle = search.trim().toLowerCase();
  const visible = tasks.data?.filter((task) => (task.selectable || selected.includes(task.task)) && `${task.label} ${task.task} ${task.annotation_contract.description}`.toLowerCase().includes(needle));
  const categories = [...new Set(visible?.map((task) => task.category))];
  return <div className="metadata-task-picker" data-testid="dataset-task-picker">
    <div className="metadata-task-toolbar">
      <label htmlFor="metadata-task-search">{translate("Tìm bài toán AI")}<input id="metadata-task-search" data-testid="metadata-task-search" type="search" value={search} disabled={
        disabled}
      onChange={(event) => setSearch(event.target.value)} onKeyDown={(event) => {
        if (event.key === "Enter") event.preventDefault();
      }}
      placeholder={translate("OCR, detection, segmentation…")} />
      </label>
      <span>{selected.length}{` ${translate("bài toán đã chọn")}`}</span>
    </div>
    {selected.length > 0 && <div className="metadata-task-selected" aria-label={translate("Bài toán đã chọn")}>
      {selected.map((key) => <button type="button" key={key} disabled={disabled} data-testid={
        `metadata-task-remove-${key}`}
      aria-label={formatMessage("Bỏ bài toán {0}", [String(tasks.data?.find((task) => task.task === key)?.label ?? key)])}
      onClick={() => onChange(selected.filter((task) => task !== key))}>
        {tasks.data?.find((task) => task.task === key)?.label ?? key}<span aria-hidden="true">×</span>
      </button>)}
    </div>}
    {tasks.isPending && <p role="status">{translate("Đang tải danh sách bài toán…")}</p>}
    {tasks.error && <div className="note error" role="alert">{tasks.error.message}
      <button type="button" className="btn" disabled={disabled || tasks.isFetching} onClick={() => {
        void tasks.refetch();
      }}>{translate("Tải lại bài toán")}</button>
    </div>}
    {!tasks.error && categories.map((category, index) => {
      const items = visible!.filter((task) => task.category === category);
      return <details key={category} className="metadata-task-group"
        open={!!needle || (selected.length === 0 && index === 0) || items.some((task) => selected.includes(task.task))}>
        <summary>{category}<span>{items.length}{` ${translate("bài toán")}`}</span></summary>
        <div className="task-visual-grid">
          {items.map((task) => <button type="button" key={task.task} data-testid={`metadata-task-${task.task}`}
            className={`task-visual-card${selected.includes(task.task) ? " selected" : ""}`} disabled={disabled}
            aria-pressed={selected.includes(task.task)} onClick={() => onChange(toggle(selected, task.task))}>
            <TaskIllustration task={task.task} />
            <span className="metadata-task-copy"><strong>{task.label}</strong></span>
            <span className="task-card-check" aria-hidden="true">{selected.includes(task.task) ? "✓" : ""}</span>
          </button>)}
        </div>
      </details>;
    })}
    {visible?.length === 0 && !tasks.error && <p role="status">{translate("Không tìm thấy bài toán phù hợp.")}</p>}
  </div>;
}
