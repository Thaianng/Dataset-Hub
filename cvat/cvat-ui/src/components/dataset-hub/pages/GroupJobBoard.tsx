import { formatMessage, translate } from "i18n";
import { useMemo, useState, type DragEvent } from "react";
import {
  Alert, Button, InputNumber, Modal, Space,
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
    try {
      await perform(async () => {
        for (const [group, ids] of byGroup) {
          for (let start = 0; start < ids.length; start += 1000) {
            await bindPartnerGroup(item.id, group, ids.slice(start, start + 1000));
          }
        }
        return { ok: true };
      });
      setMoves(new Map());
      onClose();
    } finally { setSaving(false); }
  }

  const columns: { key: Column; title: string; hint?: string }[] = [
    { key: "none", title: translate("Chưa có nhóm") },
    ...item.groups.map((group) => ({
      key: group.id,
      title: group.name,
      hint: formatMessage("{0} annotator", [String(group.annotator_ids.length)]),
    })),
  ];

  return <Modal rootClassName="dataset-hub-page" className="group-job-board-modal" open={open} width="min(1400px, 96vw)"
    title={formatMessage("Phân job cho nhóm · {0}", [item.dataset_name])} onCancel={onClose} destroyOnClose
    okText={formatMessage("Lưu {0} thay đổi", [String(moves.size)])} cancelText={translate("Hủy")}
    okButtonProps={{ disabled: moves.size === 0, "data-testid": "group-board-save" } as ButtonProps}
    confirmLoading={saving} onOk={() => { void save(); }}>
    <p className="group-job-board-help">{translate("Kéo thẻ job sang cột nhóm. Bấm vào thẻ để chọn nhiều job rồi kéo một lần. Job đang review hoặc nghiệm thu không chuyển được.")}</p>
    {warning && <Alert type="warning" showIcon closable message={warning} onClose={() => setWarning(null)} />}
    <div className="group-job-board" data-testid="group-job-board">
      {columns.map((column) => {
        const cards = jobs.filter((job) => placement(job) === column.key);
        return <section key={String(column.key)} className={`group-job-column${over === column.key ? " over" : ""}`}
          data-testid={`group-board-column-${column.key}`}
          onDragOver={(event) => { event.preventDefault(); setOver(column.key); }}
          onDragLeave={() => setOver((current) => (current === column.key ? null : current))}
          onDrop={(event) => onDrop(event, column.key)}>
          <header>
            <strong>{column.title}</strong>
            <span>{formatMessage("{0} job", [String(cards.length)])}{column.hint ? ` · ${column.hint}` : ""}</span>
          </header>
          {column.key !== "none" && <Space.Compact size="small" className="group-job-take">
            <InputNumber min={1} max={1000} placeholder={translate("Số job")} value={take[column.key] ?? null}
              aria-label={formatMessage("Số job chưa có nhóm đưa vào {0}", [column.title])}
              data-testid={`group-board-take-count-${column.key}`}
              onChange={(value) => setTake((current) => ({ ...current, [column.key as number]: value }))} />
            <Button data-testid={`group-board-take-${column.key}`} disabled={!take[column.key]}
              onClick={() => takeUngrouped(column.key as number)}>{translate("Lấy từ chưa có nhóm")}</Button>
          </Space.Compact>}
          {selected.size > 0 && <Button size="small" type="dashed" className="group-job-drop-here"
            data-testid={`group-board-move-here-${column.key}`} onClick={() => moveTo([...selected], column.key)}>
            {formatMessage("Đưa {0} job đã chọn vào đây", [String(selected.size)])}</Button>}
          <div className="group-job-cards">
            {cards.map((job) => {
              const changed = moves.has(job.id);
              return <button type="button" key={job.id} draggable={movable(job)}
                className={`group-job-card${selected.has(job.id) ? " selected" : ""}${changed ? " changed" : ""}${movable(job) ? "" : " locked"}`}
                data-testid={`group-board-job-${job.id}`} aria-pressed={selected.has(job.id)}
                title={movable(job) ? undefined : translate("Job đang review hoặc nghiệm thu")}
                onDragStart={(event) => event.dataTransfer.setData("text/plain", String(job.id))}
                onClick={() => movable(job) && setSelected((current) => {
                  const next = new Set(current);
                  if (!next.delete(job.id)) next.add(job.id);
                  return next;
                })}>
                <strong>#{job.id}</strong>
                <span>{formatMessage("{0} ảnh", [String(job.images)])}</span>
                {job.assignee_id !== null && <small>{names.get(job.assignee_id) ?? `#${job.assignee_id}`}</small>}
              </button>;
            })}
          </div>
        </section>;
      })}
    </div>
  </Modal>;
}
