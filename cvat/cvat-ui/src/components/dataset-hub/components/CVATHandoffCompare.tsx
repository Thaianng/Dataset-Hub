import { formatMessage, translate } from "i18n";
import { intlLocale } from "i18n/language";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import {
  Alert, Empty, Spin, Switch, Tag,
} from "antd";
import type { CombinedState } from "reducers";
import { activateObject } from "actions/annotation-actions";
import type { Label, ObjectState } from "cvat-core-wrapper";
import { attributeDisplayText } from "cvat-canvas/src/typescript/attributeText";
import { HighlightSeverity } from "cvat-canvas/src/typescript/canvasModel";
import { getCVATHandoffShapes, type CVATHandoffShapes } from "../api/client";
import {
  compareHandoff, wordDiff, type DiffObject, type FieldChange, type HandoffChange,
} from "./handoffDiff";

const PREVIEW_LENGTH = 240;

function defaults(label: Label): Record<string, string> {
  return Object.fromEntries(label.attributes.map((attribute) => [attribute.name, attribute.defaultValue]));
}

/** Hand-off objects arrive as CVAT import rows; unlisted attributes take their label default, as CVAT shows them. */
function handoffObjects(data: CVATHandoffShapes, labels: Label[]): DiffObject[] {
  const byId = new Map(labels.map((label) => [label.id as number, label]));
  const objects: DiffObject[] = [];
  const add = (kind: DiffObject["kind"], type: string, labelId: number, points: number[], rotation: number,
    attributes: { spec_id: number; value: string }[]): void => {
    const label = byId.get(labelId);
    const names = new Map(label?.attributes.map((attribute) => [attribute.id as number, attribute.name]) ?? []);
    const values = label ? defaults(label) : {};
    for (const attribute of attributes) values[names.get(attribute.spec_id) ?? `#${attribute.spec_id}`] = attribute.value;
    objects.push({
      clientID: null, kind, type, label: label?.name ?? `#${labelId}`, points, rotation, attributes: values,
    });
  };
  for (const shape of data.shapes) add("shape", shape.type, shape.label_id, shape.points, shape.rotation ?? 0, shape.attributes);
  for (const tag of data.tags) add("tag", "tag", tag.label_id, [], 0, tag.attributes);
  return objects;
}

function currentObjects(states: ObjectState[]): DiffObject[] {
  return states.filter((state) => !state.isGroundTruth && !state.outside && state.clientID !== null).map((state) => {
    const names = new Map(state.label.attributes.map((attribute) => [attribute.id as number, attribute.name]));
    const values = defaults(state.label);
    for (const [id, value] of Object.entries(state.attributes)) values[names.get(Number(id)) ?? `#${id}`] = value;
    const tag = state.objectType === "tag";
    return {
      clientID: state.clientID,
      kind: tag ? "tag" : "shape",
      type: tag ? "tag" : state.shapeType,
      label: state.label.name,
      points: tag ? [] : [...(state.points ?? [])],
      rotation: state.rotation ?? 0,
      attributes: values,
    } as DiffObject;
  });
}

function attributeName(name: string): string {
  return name === "content" ? translate("Nội dung") : name;
}

function shorten(text: string): string {
  return text.length > PREVIEW_LENGTH ? `${text.slice(0, PREVIEW_LENGTH - 1)}…` : text;
}

function TextChange({ change }: { change: FieldChange }): JSX.Element {
  const before = attributeDisplayText(change.before);
  const after = attributeDisplayText(change.after);
  return <div className="hub-handoff-field" data-testid={`handoff-field-${change.name}`}>
    <div className="hub-handoff-field-name">{attributeName(change.name)}</div>
    {before === after ? <p className="hub-handoff-note">{translate("Chỉ đổi định dạng, chữ hiển thị giữ nguyên.")}</p> :
      <p className="hub-handoff-text">{wordDiff(before, after).map((part, index) => (
        part.op === "same" ? <span key={index}>{part.text}</span> : part.op === "del" ?
          <del key={index}>{part.text}</del> : <ins key={index}>{part.text}</ins>
      ))}</p>}
  </div>;
}

function ObjectPreview({ object, removed }: { object: DiffObject; removed: boolean }): JSX.Element | null {
  const content = attributeDisplayText(object.attributes.content ?? "");
  if (!content) return null;
  return <p className={`hub-handoff-text${removed ? " hub-handoff-removed-text" : ""}`}>{shorten(content)}</p>;
}

const KIND_TAG = {
  modified: { color: "orange", text: "Sửa" },
  added: { color: "green", text: "Thêm" },
  removed: { color: "red", text: "Xoá" },
} as const;

function ChangeCard({ change, onSelect }: { change: HandoffChange; onSelect(clientID: number): void }): JSX.Element {
  const object = change.after ?? change.before as DiffObject;
  const clientID = change.after?.clientID ?? null;
  const body = <>
    <div className="hub-handoff-card-head">
      <Tag color={KIND_TAG[change.kind].color}>{translate(KIND_TAG[change.kind].text)}</Tag>
      <strong>{object.label}</strong>
      {clientID !== null && <span className="hub-handoff-id">#{clientID}</span>}
    </div>
    {change.label && <p className="hub-handoff-text">{translate("Nhãn")}: <del>{change.label.before}</del>{" → "}
      <ins>{change.label.after}</ins></p>}
    {change.moved && <p className="hub-handoff-note">{translate("Đã di chuyển hoặc đổi kích thước vùng.")}</p>}
    {change.attributes.map((field) => <TextChange key={field.name} change={field} />)}
    {change.kind !== "modified" && <ObjectPreview object={object} removed={change.kind === "removed"} />}
    {change.kind === "removed" && <p className="hub-handoff-note">{translate("Có trong bản giao, không còn trên ảnh.")}</p>}
  </>;
  if (clientID === null) {
    return <li className={`hub-handoff-card hub-handoff-${change.kind}`} data-testid="handoff-change">
      <div className="hub-handoff-body">{body}</div>
    </li>;
  }
  return <li className={`hub-handoff-card hub-handoff-${change.kind}`} data-testid="handoff-change">
    <button type="button" className="hub-handoff-body hub-handoff-select" onClick={() => onSelect(clientID)}
      aria-label={formatMessage("Chọn đối tượng #{0} trên ảnh", [String(clientID)])}>{body}</button>
  </li>;
}

/** Live comparison of the current frame with the labels it was handed to the annotator with. */
export default function CVATHandoffCompare(): JSX.Element {
  const dispatch = useDispatch();
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const filename = useSelector((state: CombinedState) => state.annotation.player.frame.filename);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const states = useSelector((state: CombinedState) => state.annotation.annotations.states) as ObjectState[];
  const canvas = useSelector((state: CombinedState) => state.annotation.canvas.instance);
  const userId = useSelector((state: CombinedState) => state.auth.user?.id);
  const [highlight, setHighlight] = useState(true);
  const query = useQuery({
    queryKey: ["cvat", userId, "handoff", job?.id, filename],
    queryFn: ({ signal }) => getCVATHandoffShapes(job?.id as number, filename, signal),
    enabled: !!job && !!filename,
    staleTime: Infinity,
    retry: false,
  });
  const comparison = useMemo(() => {
    if (!job || !query.data || query.data.frame !== frame) return null;
    return compareHandoff(handoffObjects(query.data, job.labels), currentObjects(states));
  }, [job, query.data, frame, states]);
  const highlighted = useMemo(() => (comparison?.changes ?? [])
    .map((change) => change.after?.clientID).filter((id): id is number => typeof id === "number"), [comparison]);
  const highlightKey = highlight ? highlighted.join(",") : "";
  useEffect(() => {
    if (!canvas || !("highlight" in canvas)) return undefined;
    const ids = highlightKey ? highlightKey.split(",").map(Number) : [];
    canvas.highlight(ids, ids.length ? HighlightSeverity.WARNING : null);
    return () => { canvas.highlight([], null); };
  }, [canvas, highlightKey]);

  const count = (kind: HandoffChange["kind"]): number => comparison?.changes.filter((change) => change.kind === kind).length ?? 0;
  const error = query.error instanceof Error ? query.error.message : null;
  return <div className="hub-handoff" data-testid="cvat-handoff-panel">
    {query.data && <p className="hub-handoff-meta">{formatMessage("Bản giao lúc {0}. So sánh cả chỉnh sửa chưa Save.", [
      new Date(query.data.handed_off_at).toLocaleString(intlLocale)])}</p>}
    {query.isFetching && <Spin size="small" />}
    {error && <Alert type="error" showIcon message={translate("Không tải được bản giao")} description={error} />}
    {query.data && query.data.frame !== frame && <Alert type="warning" showIcon
      message={translate("Ảnh đã đổi trong khi tải. Mở lại bảng so sánh.")} />}
    {comparison && <>
      <div className="hub-handoff-summary" data-testid="cvat-handoff-summary">
        <Tag color="orange">{formatMessage("{0} sửa", [String(count("modified"))])}</Tag>
        <Tag color="green">{formatMessage("{0} thêm", [String(count("added"))])}</Tag>
        <Tag color="red">{formatMessage("{0} xoá", [String(count("removed"))])}</Tag>
        <Tag>{formatMessage("{0} giữ nguyên", [String(comparison.unchanged)])}</Tag>
      </div>
      <label className="hub-handoff-switch">
        <Switch size="small" checked={highlight} onChange={setHighlight} data-testid="cvat-handoff-highlight" />
        {translate("Tô sáng vùng thêm/sửa trên ảnh")}
      </label>
      {comparison.changes.length ? <ul className="hub-handoff-list">
        {comparison.changes.map((change, index) => <ChangeCard key={`${change.kind}-${change.after?.clientID ?? `b${index}`}`}
          change={change} onSelect={(clientID) => dispatch(activateObject(clientID, null, null))} />)}
      </ul> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Không có thay đổi so với bản giao.")} />}
    </>}
  </div>;
}
