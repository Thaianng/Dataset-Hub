import { formatMessage, translate } from "i18n";
import {
  useEffect, useMemo, useRef, useState, type DragEvent,
} from "react";
import {
  Alert, Button, Checkbox, InputNumber, Modal, Space, message,
} from "antd";
import type { ButtonProps } from "antd";
import { bindPartnerGroup, type DatasetEngagement, type EngagementJob } from "../api/client";

type Column = number | "none";
type Props = {
  item: DatasetEngagement; open: boolean; onClose: () => void;
  perform: (action: () => Promise<object>) => Promise<void>;
};

/**
 * Board for a partner manager to decide which jobs each group works on: drag job cards (or a selection of
 * cards) onto a group, or pull the next N ungrouped jobs into a group, then save. Only jobs still in the
 * annotation stage move, and a job whose annotator is outside a group cannot go to that group.
 */
export default function GroupJobBoard({
  item, open, onClose, perform,
}: Props): JSX.Element {
  const [moves, setMoves] = useState<Map<number, number>>(new Map());
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [take, setTake] = useState<Record<number, number | null>>({});
  const [warning, setWarning] = useState<string | null>(null);
  const [over, setOver] = useState<Column | null>(null);
  const [saving, setSaving] = useState(false);
  const [source, setSource] = useState<Column>("none");
  const [anchor, setAnchor] = useState<number | null>(null);
  const [pick, setPick] = useState<number | null>(null);
  const [autoAssign, setAutoAssign] = useState(true);
  const jobs = useMemo(() => [...item.jobs].sort((a, b) => a.id - b.id), [item.jobs]);
  const names = useMemo(() => new Map(item.members.map((member) => [member.id, member.name])), [item.members]);
  const placement = (job: EngagementJob): Column => moves.get(job.id) ?? job.group_id ?? "none";
  const movable = (job: EngagementJob): boolean => job.stage === "annotation";

  function moveTo(ids: number[], target: Column): void {
    const refused: string[] = [];
    const next = new Map(moves);
    for (const id of ids) {
      const job = jobs.find((entry) => entry.id === id);
      if (!job || !movable(job)) continue;
      if (target === "none") {
        // Ungrouping is not an operation of the Hub; only an unsaved move can be taken back.
        if (job.group_id === null) next.delete(id); else refused.push(`#${id}`);
        continue;
      }
      const group = item.groups.find((entry) => entry.id === target);
      if (job.assignee_id !== null && group && !group.annotator_ids.includes(job.assignee_id)) {
        refused.push(`#${id}`);
        continue;
      }
      if (job.group_id === target) next.delete(id); else next.set(id, target);
    }
    setMoves(next);
    setSelected(new Set());
    setWarning(refused.length ? formatMessage(
      "Không chuyển được {0}: người đang làm không thuộc nhóm đích, hoặc job đã có nhóm thì không đưa về \"Chưa có nhóm\".",
      [refused.slice(0, 8).join(", ") + (refused.length > 8 ? "…" : "")],
    ) : null);
  }

  function takeUngrouped(group: number): void {
    const count = take[group] ?? 0;
    const free = jobs.filter((job) => placement(job) === "none" && movable(job) && job.assignee_id === null)
      .slice(0, count).map((job) => job.id);
    moveTo(free, group);
  }

  function onDrop(event: DragEvent, target: Column): void {
    event.preventDefault();
    setOver(null);
    const dragged = Number(event.dataTransfer.getData("text/plain"));
    if (!dragged) return;
    moveTo(selected.has(dragged) ? [...selected] : [dragged], target);
  }

  async function save(): Promise<void> {
    const byGroup = new Map<number, number[]>();
    moves.forEach((group, job) => byGroup.set(group, [...(byGroup.get(group) ?? []), job]));
    setSaving(true);
    let assigned = 0;
    try {
      await perform(async () => {
        for (const [group, ids] of byGroup) {
          for (let start = 0; start < ids.length; start += 1000) {
            assigned += (await bindPartnerGroup(item.id, group, ids.slice(start, start + 1000), autoAssign)).assigned;
          }
        }
        return { ok: true };
      });
      if (autoAssign) void message.info(formatMessage("Đã tự giao {0} job cho annotator", [String(assigned)]));
      setMoves(new Map());
      onClose();
    } finally { setSaving(false); }
  }

  const groupName = (key: Column): string => (key === "none" ? translate("Chưa có nhóm") :
    item.groups.find((group) => group.id === key)?.name ?? `#${key}`);
  const sourceCards = jobs.filter((job) => placement(job) === source);
  const selectable = sourceCards.filter(movable);

  function toggle(job: EngagementJob, range: boolean): void {
    if (!movable(job)) return;
    setSelected((current) => {
      const next = new Set(current);
      if (range && anchor !== null) {
        // Shift+click selects every movable job between the last clicked card and this one.
        const ids = selectable.map((entry) => entry.id);
        const [from, to] = [ids.indexOf(anchor), ids.indexOf(job.id)].sort((a, b) => a - b);
        if (from >= 0) ids.slice(from, to + 1).forEach((id) => next.add(id));
      } else if (!next.delete(job.id)) next.add(job.id);
      return next;
    });
    setAnchor(job.id);
  }

  function dropProps(target: Column): object {
    return {
      onDragOver: (event: DragEvent) => { event.preventDefault(); setOver(target); },
      onDragLeave: () => setOver((current) => (current === target ? null : current)),
      onDrop: (event: DragEvent) => onDrop(event, target),
    };
  }

  const targets: Column[] = ["none", ...item.groups.map((group) => group.id)];
  const pendingFor = (key: Column): number => [...moves.values()].filter((group) => group === key).length;

  return <Modal rootClassName="dataset-hub-page" className="group-job-board-modal" open={open} width="min(1280px, 96vw)"
    title={formatMessage("Phân job cho nhóm · {0}", [item.dataset_name])} onCancel={onClose} destroyOnClose
    okText={formatMessage("Lưu {0} thay đổi", [String(moves.size)])} cancelText={translate("Hủy")}
    okButtonProps={{ disabled: moves.size === 0, "data-testid": "group-board-save" } as ButtonProps}
    confirmLoading={saving} onOk={() => { void save(); }}>
    <p className="group-job-board-help">{translate("Chọn job ở danh sách bên trái (Shift+click để chọn một dải), rồi kéo thả hoặc bấm \"Đưa vào\" ở ô nhóm bên phải. Bấm tên một nhóm để xem job của nhóm đó.")}</p>
    <Checkbox className="group-job-auto-assign" checked={autoAssign} data-testid="group-board-auto-assign"
      onChange={(event) => setAutoAssign(event.target.checked)}>
      {translate("Tự giao job chưa có người cho annotator trong nhóm (ai ít job hơn nhận trước, không vượt hạn mức)")}
    </Checkbox>
    {warning && <Alert type="warning" showIcon closable message={warning} onClose={() => setWarning(null)} />}
    <div className="group-job-board" data-testid="group-job-board">
      <section className={`group-job-source${over === source ? " over" : ""}`} data-testid={`group-board-column-${source}`}
        {...dropProps(source)}>
        <header>
          <strong>{groupName(source)}</strong>
          <span>{formatMessage("{0} job", [String(sourceCards.length)])}</span>
          {source !== "none" && <Button size="small" type="link" data-testid="group-board-show-ungrouped"
            onClick={() => { setSource("none"); setSelected(new Set()); }}>{translate("← Chưa có nhóm")}</Button>}
        </header>
        <div className="group-job-source-tools">
          <Space.Compact size="small">
            <InputNumber min={1} max={1000} placeholder={translate("Số job")} value={pick}
              aria-label={translate("Số job đầu danh sách cần chọn")} data-testid="group-board-pick-count"
              onChange={(value) => setPick(value)} />
            <Button data-testid="group-board-pick" disabled={!pick} onClick={() => {
              setSelected(new Set(selectable.filter((job) => job.assignee_id === null || source !== "none")
                .slice(0, pick ?? 0).map((job) => job.id)));
            }}>{translate("Chọn N job đầu")}</Button>
          </Space.Compact>
          <Button size="small" onClick={() => setSelected(new Set(selectable.map((job) => job.id)))}>
            {translate("Chọn tất cả")}</Button>
          {selected.size > 0 && <Button size="small" type="text" onClick={() => setSelected(new Set())}>
            {formatMessage("Bỏ chọn ({0})", [String(selected.size)])}</Button>}
        </div>
        <div className="group-job-cards">
          {sourceCards.length === 0 && <p className="group-job-empty">{translate("Không có job")}</p>}
          {sourceCards.map((job) => {
            const changed = moves.has(job.id);
            return <button type="button" key={job.id} draggable={movable(job)}
              className={`group-job-card${selected.has(job.id) ? " selected" : ""}${changed ? " changed" : ""}${movable(job) ? "" : " locked"}`}
              data-testid={`group-board-job-${job.id}`} aria-pressed={selected.has(job.id)}
              title={movable(job) ? undefined : translate("Job đang review hoặc nghiệm thu")}
              onDragStart={(event) => {
                event.dataTransfer.setData("text/plain", String(job.id));
                if (!selected.has(job.id)) setSelected(new Set([job.id]));
              }}
              onClick={(event) => toggle(job, event.shiftKey)}>
              <strong>#{job.id}</strong>
              <span>{formatMessage("{0} ảnh", [String(job.images)])}</span>
              {job.assignee_id !== null && <small>{names.get(job.assignee_id) ?? `#${job.assignee_id}`}</small>}
            </button>;
          })}
        </div>
      </section>
      <div className="group-job-targets" role="list" aria-label={translate("Các nhóm")}>
        {targets.filter((key) => key !== source).map((key) => {
          const count = jobs.filter((job) => placement(job) === key).length;
          const group = item.groups.find((entry) => entry.id === key);
          const pending = pendingFor(key);
          return <div role="listitem" key={String(key)} data-testid={`group-board-target-${key}`}
            className={`group-job-target${over === key ? " over" : ""}${key === "none" ? " ungrouped" : ""}`} {...dropProps(key)}>
            <button type="button" className="group-job-target-name" data-testid={`group-board-open-${key}`}
              title={translate("Xem job của nhóm này")} onClick={() => { setSource(key); setSelected(new Set()); }}>
              <strong>{groupName(key)}</strong>
              <JobCount value={count} testId={`group-board-count-${key}`} />
              <span>{group ? formatMessage("{0} annotator", [String(group.annotator_ids.length)]) : ""}
                {pending > 0 && <em>{formatMessage("+{0} chưa lưu", [String(pending)])}</em>}</span>
            </button>
            <Button size="small" type={selected.size ? "primary" : "default"} disabled={!selected.size}
              data-testid={`group-board-move-here-${key}`} onClick={() => moveTo([...selected], key)}>
              {selected.size ? formatMessage("Đưa {0} vào", [String(selected.size)]) : translate("Đưa vào")}</Button>
            {key !== "none" && <Space.Compact size="small" className="group-job-take">
              <InputNumber min={1} max={1000} placeholder="+N" value={take[key as number] ?? null}
                aria-label={formatMessage("Số job chưa có nhóm đưa vào {0}", [groupName(key)])}
                data-testid={`group-board-take-count-${key}`}
                onChange={(value) => setTake((current) => ({ ...current, [key as number]: value }))} />
              <Button data-testid={`group-board-take-${key}`} disabled={!take[key as number]}
                title={translate("Lấy từ chưa có nhóm")} onClick={() => takeUngrouped(key as number)}>
                {translate("Lấy")}</Button>
            </Space.Compact>}
          </div>;
        })}
      </div>
    </div>
  </Modal>;
}

/** Job total of a group tile; replays a short pulse, green when it grew and amber when it shrank. */
function JobCount({ value, testId }: { value: number; testId: string }): JSX.Element {
  const previous = useRef(value);
  const [change, setChange] = useState<{ direction: "up" | "down"; delta: number; run: number } | null>(null);
  useEffect(() => {
    if (value !== previous.current) {
      const delta = value - previous.current;
      setChange((current) => ({ direction: delta > 0 ? "up" : "down", delta, run: (current?.run ?? 0) + 1 }));
      previous.current = value;
    }
  }, [value]);
  return <span className="group-job-count" data-testid={testId}>
    <b key={change?.run ?? 0} className={[change ? `pulse-${change.direction}` : "", value ? "" : "zero"].join(" ").trim() || undefined}>
      {value}</b>
    <small>{translate("job")}</small>
    {change && <i key={`delta-${change.run}`} className={`group-job-count-delta ${change.direction}`} aria-hidden>
      {change.delta > 0 ? `+${change.delta}` : change.delta}</i>}
  </span>;
}
