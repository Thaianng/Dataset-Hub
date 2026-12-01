import { formatMessage, translate } from "i18n";
import { intlLocale } from "i18n/language";
import { useQuery } from "@tanstack/react-query";
import {
  useCallback, useEffect, useMemo, useRef, useState,
} from "react";
import { useDispatch, useSelector } from "react-redux";
import {
  Alert, Button, Empty, Spin, Switch, Tag,
} from "antd";
import type { CombinedState } from "reducers";
import { activateObject } from "actions/annotation-actions";
import type { Label, ObjectState } from "cvat-core-wrapper";
import { attributeDisplayText } from "cvat-canvas/src/typescript/attributeText";
import { getCVATHandoffShapes, type CVATHandoffShapes } from "../api/client";
import {
  compareHandoff, wordDiff, type DiffObject, type FieldChange, type HandoffChange,
  type HandoffComparison,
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

const KIND = {
  modified: { color: "orange", text: "Sửa", stroke: "#fa8c16" },
  added: { color: "green", text: "Thêm", stroke: "#389e0d" },
  removed: { color: "red", text: "Xoá", stroke: "#cf1322" },
} as const;

type Box = [number, number, number, number];
interface View { x: number; y: number; w: number; h: number }

function bounds(object: DiffObject): Box | null {
  if (object.kind !== "shape" || object.points.length < 2) return null;
  if (object.type === "ellipse") {
    const [cx, cy, rightX, topY] = object.points;
    const rx = Math.abs(rightX - cx);
    const ry = Math.abs(cy - topY);
    return [cx - rx, cy - ry, cx + rx, cy + ry];
  }
  const xs = object.points.filter((_, index) => index % 2 === 0);
  const ys = object.points.filter((_, index) => index % 2 === 1);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

function pairs(points: number[]): string {
  const result: string[] = [];
  for (let index = 0; index + 1 < points.length; index += 2) result.push(`${points[index]},${points[index + 1]}`);
  return result.join(" ");
}

/** One object drawn in image coordinates; strokes stay one screen pixel wide at any zoom. */
function ShapeMark({
  object, stroke, width, fill, dashed,
}: {
  object: DiffObject; stroke: string; width: number; fill: string; dashed: boolean;
}): JSX.Element | null {
  const box = bounds(object);
  if (!box) return null;
  const style = {
    stroke,
    strokeWidth: width,
    fill,
    vectorEffect: "non-scaling-stroke" as const,
    strokeDasharray: dashed ? "6 4" : undefined,
  };
  const { points, type, rotation } = object;
  if (type === "rectangle") {
    const [x1, y1, x2, y2] = points;
    return <rect x={x1} y={y1} width={x2 - x1} height={y2 - y1} style={style}
      transform={rotation ? `rotate(${rotation} ${(x1 + x2) / 2} ${(y1 + y2) / 2})` : undefined} />;
  }
  if (type === "polygon") return <polygon points={pairs(points)} style={style} />;
  if (type === "polyline") return <polyline points={pairs(points)} style={{ ...style, fill: "none" }} />;
  if (type === "ellipse") {
    const [cx, cy, rightX, topY] = points;
    return <ellipse cx={cx} cy={cy} rx={Math.abs(rightX - cx)} ry={Math.abs(cy - topY)} style={style}
      transform={rotation ? `rotate(${rotation} ${cx} ${cy})` : undefined} />;
  }
  return <rect x={box[0]} y={box[1]} width={box[2] - box[0]} height={box[3] - box[1]} style={style} />;
}

/** The frame image of the current job, as an object URL for both panes. */
function useFrameImage(): { url: string | null; width: number; height: number } {
  const frameData = useSelector((state: CombinedState) => state.annotation.player.frame.data);
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let created: string | null = null;
    let cancelled = false;
    setUrl(null);
    (async () => {
      if (!frameData) return;
      const { imageData } = await frameData.data();
      let blob: Blob;
      if (imageData instanceof Blob) blob = imageData;
      else {
        const canvas = document.createElement("canvas");
        canvas.width = imageData.width;
        canvas.height = imageData.height;
        canvas.getContext("2d")?.drawImage(imageData, 0, 0);
        blob = await new Promise<Blob>((resolve, reject) => {
          canvas.toBlob((value) => (value ? resolve(value) : reject(new Error("frame"))), "image/jpeg", 0.9);
        });
      }
      if (cancelled) return;
      created = URL.createObjectURL(blob);
      setUrl(created);
    })().catch(() => { if (!cancelled) setUrl(null); });
    return () => {
      cancelled = true;
      if (created) URL.revokeObjectURL(created);
    };
  }, [frameData]);
  return { url, width: frameData?.width ?? 0, height: frameData?.height ?? 0 };
}

interface Mark { object: DiffObject; number: number | null; kind: HandoffChange["kind"] | null }

function Pane({
  title, marks, image, view, onView, active, onActive, showUnchanged, testId,
}: {
  title: string; marks: Mark[]; image: { url: string | null; width: number; height: number }; view: View;
  onView(next: View): void; active: number | null; onActive(number: number): void; showUnchanged: boolean;
  testId: string;
}): JSX.Element {
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ x: number; y: number; view: View } | null>(null);
  const toImage = (clientX: number, clientY: number): [number, number] => {
    const rect = svg.current?.getBoundingClientRect();
    if (!rect) return [view.x, view.y];
    const scale = Math.max(view.w / rect.width, view.h / rect.height);
    const offsetX = (rect.width * scale - view.w) / 2;
    const offsetY = (rect.height * scale - view.h) / 2;
    return [view.x - offsetX + (clientX - rect.left) * scale, view.y - offsetY + (clientY - rect.top) * scale];
  };
  useEffect(() => {
    const element = svg.current;
    if (!element) return undefined;
    const wheel = (event: WheelEvent): void => {
      event.preventDefault();
      const [x, y] = toImage(event.clientX, event.clientY);
      const factor = event.deltaY > 0 ? 1.2 : 1 / 1.2;
      const w = Math.min(Math.max(view.w * factor, 20), image.width * 4 || view.w);
      const h = w * (view.h / view.w);
      onView({
        x: x - (x - view.x) * (w / view.w), y: y - (y - view.y) * (h / view.h), w, h,
      });
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  });
  const badge = Math.max(view.w, view.h) / 40;
  const ordered = [...marks].sort((a, b) => Number(a.kind !== null) - Number(b.kind !== null) ||
    Number(a.number === active) - Number(b.number === active));
  return <section className="hub-handoff-pane" data-testid={testId}>
    <header>{title}</header>
    <svg ref={svg} viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`} role="img" aria-label={title}
      onPointerDown={(event) => {
        if ((event.target as Element).closest("[data-change]")) return;
        drag.current = { x: event.clientX, y: event.clientY, view };
        (event.currentTarget as SVGSVGElement).setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        const start = drag.current;
        const rect = svg.current?.getBoundingClientRect();
        if (!start || !rect) return;
        const scale = Math.max(start.view.w / rect.width, start.view.h / rect.height);
        onView({
          ...start.view,
          x: start.view.x - (event.clientX - start.x) * scale,
          y: start.view.y - (event.clientY - start.y) * scale,
        });
      }}
      onPointerUp={() => { drag.current = null; }}>
      {image.url && <image href={image.url} x={0} y={0} width={image.width} height={image.height}
        preserveAspectRatio="none" data-testid={`${testId}-image`} />}
      {ordered.map((mark, index) => {
        if (mark.kind === null) {
          return showUnchanged ? <g key={`u${index}`} data-unchanged="">
            <ShapeMark object={mark.object} stroke="#8c8c8c" width={1} fill="none" dashed={false} />
          </g> : null;
        }
        const box = bounds(mark.object);
        const { stroke } = KIND[mark.kind];
        const focused = active === mark.number;
        const dim = active !== null && !focused;
        return <g key={`c${mark.number}`} data-change={mark.number} data-kind={mark.kind}
          opacity={dim ? 0.35 : 1} style={{ cursor: "pointer" }} onClick={() => onActive(mark.number as number)}>
          <ShapeMark object={mark.object} stroke={stroke} width={focused ? 3 : 2} fill={`${stroke}22`}
            dashed={mark.kind === "removed"} />
          {box && <g transform={`translate(${box[0]} ${box[1]})`}>
            <rect x={0} y={-badge} width={badge * (String(mark.number).length * 0.62 + 0.5)} height={badge}
              fill={stroke} rx={badge / 5} />
            <text x={badge * 0.25} y={-badge * 0.22} fontSize={badge * 0.8} fill="#fff" fontWeight={700}>{mark.number}</text>
          </g>}
        </g>;
      })}
    </svg>
  </section>;
}

function ChangeCard({
  change, number, active, onFocus, onSelect,
}: {
  change: HandoffChange; number: number; active: boolean; onFocus(): void; onSelect(clientID: number): void;
}): JSX.Element {
  const object = change.after ?? change.before as DiffObject;
  const clientID = change.after?.clientID ?? null;
  return <li className={`hub-handoff-card hub-handoff-${change.kind}${active ? " hub-handoff-active" : ""}`}
    data-testid="handoff-change" data-change={number}>
    <button type="button" className="hub-handoff-body hub-handoff-select" onClick={onFocus}
      aria-label={formatMessage("Xem thay đổi {0} trên hai ảnh", [String(number)])}>
      <div className="hub-handoff-card-head">
        <span className="hub-handoff-number" style={{ background: KIND[change.kind].stroke }}>{number}</span>
        <Tag color={KIND[change.kind].color}>{translate(KIND[change.kind].text)}</Tag>
        <strong>{object.label}</strong>
        {object.kind === "tag" && <span className="hub-handoff-note">{translate("cả ảnh")}</span>}
      </div>
      {change.label && <p className="hub-handoff-text">{translate("Nhãn")}: <del>{change.label.before}</del>{" → "}
        <ins>{change.label.after}</ins></p>}
      {change.moved && <p className="hub-handoff-note">{translate("Đã di chuyển hoặc đổi kích thước vùng.")}</p>}
      {change.attributes.map((field) => <TextChange key={field.name} change={field} />)}
      {change.kind !== "modified" && <ObjectPreview object={object} removed={change.kind === "removed"} />}
      {change.kind === "removed" && <p className="hub-handoff-note">{translate("Có trong bản giao, không còn trên ảnh.")}</p>}
    </button>
    {clientID !== null && <Button type="link" size="small" className="hub-handoff-goto" onClick={() => onSelect(clientID)}>
      {formatMessage("Chọn #{0} trong CVAT", [String(clientID)])}</Button>}
  </li>;
}

function marksOf(comparison: HandoffComparison, before: DiffObject[], after: DiffObject[]): [Mark[], Mark[]] {
  const left: Mark[] = [];
  const right: Mark[] = [];
  const changedBefore = new Set<DiffObject>();
  const changedAfter = new Set<DiffObject>();
  comparison.changes.forEach((change, index) => {
    if (change.before) {
      left.push({ object: change.before, number: index + 1, kind: change.kind });
      changedBefore.add(change.before);
    }
    if (change.after) {
      right.push({ object: change.after, number: index + 1, kind: change.kind });
      changedAfter.add(change.after);
    }
  });
  for (const object of before) if (!changedBefore.has(object)) left.push({ object, number: null, kind: null });
  for (const object of after) if (!changedAfter.has(object)) right.push({ object, number: null, kind: null });
  return [left, right];
}

function fullView(width: number, height: number): View {
  return {
    x: 0, y: 0, w: width || 1, h: height || 1,
  };
}

/** Side-by-side comparison of the current frame with the labels it was handed to the annotator with. */
export default function CVATHandoffCompare({ onSelect }: { onSelect(clientID: number): void }): JSX.Element {
  const dispatch = useDispatch();
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const filename = useSelector((state: CombinedState) => state.annotation.player.frame.filename);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const states = useSelector((state: CombinedState) => state.annotation.annotations.states) as ObjectState[];
  const userId = useSelector((state: CombinedState) => state.auth.user?.id);
  const image = useFrameImage();
  const [showUnchanged, setShowUnchanged] = useState(true);
  const [active, setActive] = useState<number | null>(null);
  const [view, setView] = useState<View>(() => fullView(image.width, image.height));
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    setView(fullView(image.width, image.height));
    setActive(null);
  }, [image.width, image.height, frame]);
  const query = useQuery({
    queryKey: ["cvat", userId, "handoff", job?.id, filename],
    queryFn: ({ signal }) => getCVATHandoffShapes(job?.id as number, filename, signal),
    enabled: !!job && !!filename,
    staleTime: Infinity,
    retry: false,
  });
  const objects = useMemo(() => {
    if (!job || !query.data || query.data.frame !== frame) return null;
    const before = handoffObjects(query.data, job.labels);
    const after = currentObjects(states);
    const comparison = compareHandoff(before, after);
    return { comparison, marks: marksOf(comparison, before, after) };
  }, [job, query.data, frame, states]);
  const comparison = objects?.comparison ?? null;

  const focus = useCallback((number: number, scroll: boolean) => {
    setActive(number);
    const change = comparison?.changes[number - 1];
    const boxes = [change?.before, change?.after].map((object) => (object ? bounds(object) : null))
      .filter((box): box is Box => box !== null);
    if (boxes.length && image.width) {
      const x1 = Math.min(...boxes.map((box) => box[0]));
      const y1 = Math.min(...boxes.map((box) => box[1]));
      const x2 = Math.max(...boxes.map((box) => box[2]));
      const y2 = Math.max(...boxes.map((box) => box[3]));
      const pad = Math.max(x2 - x1, y2 - y1) * 0.3 + 20;
      setView({
        x: x1 - pad, y: y1 - pad, w: x2 - x1 + pad * 2, h: y2 - y1 + pad * 2,
      });
    }
    if (scroll) list.current?.querySelector(`[data-change="${number}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [comparison, image.width]);

  const count = (kind: HandoffChange["kind"]): number => comparison?.changes.filter((change) => change.kind === kind).length ?? 0;
  const error = query.error instanceof Error ? query.error.message : null;
  return <div className="hub-handoff" data-testid="cvat-handoff-panel">
    <div className="hub-handoff-toolbar">
      {comparison && <div className="hub-handoff-summary" data-testid="cvat-handoff-summary">
        <Tag color="orange">{formatMessage("{0} sửa", [String(count("modified"))])}</Tag>
        <Tag color="green">{formatMessage("{0} thêm", [String(count("added"))])}</Tag>
        <Tag color="red">{formatMessage("{0} xoá", [String(count("removed"))])}</Tag>
        <Tag>{formatMessage("{0} giữ nguyên", [String(comparison.unchanged)])}</Tag>
      </div>}
      <label className="hub-handoff-switch">
        <Switch size="small" checked={showUnchanged} onChange={setShowUnchanged} data-testid="cvat-handoff-unchanged" />
        {translate("Hiện box giữ nguyên")}
      </label>
      <Button size="small" data-testid="cvat-handoff-fit" onClick={() => { setActive(null); setView(fullView(image.width, image.height)); }}>
        {translate("Toàn ảnh")}</Button>
      {query.data && <span className="hub-handoff-meta">{formatMessage("Bản giao lúc {0}. So sánh cả chỉnh sửa chưa Save.", [
        new Date(query.data.handed_off_at).toLocaleString(intlLocale)])} {translate("Lăn chuột để phóng to, kéo để di chuyển.")}</span>}
    </div>
    {query.isFetching && <Spin size="small" />}
    {error && <Alert type="error" showIcon message={translate("Không tải được bản giao")} description={error} />}
    {query.data && query.data.frame !== frame && <Alert type="warning" showIcon
      message={translate("Ảnh đã đổi trong khi tải. Mở lại bảng so sánh.")} />}
    {objects && <>
      <div className="hub-handoff-panes">
        <Pane title={translate("Bản giao (lúc giao cho người gán)")} marks={objects.marks[0]} image={image} view={view}
          onView={setView} active={active} onActive={(number) => focus(number, true)} showUnchanged={showUnchanged}
          testId="cvat-handoff-before" />
        <Pane title={translate("Bản đang gán (chờ nghiệm thu)")} marks={objects.marks[1]} image={image} view={view}
          onView={setView} active={active} onActive={(number) => focus(number, true)} showUnchanged={showUnchanged}
          testId="cvat-handoff-after" />
      </div>
      {objects.comparison.changes.length ? <ul className="hub-handoff-list" ref={list}>
        {objects.comparison.changes.map((change, index) => <ChangeCard
          key={`${change.kind}-${change.after?.clientID ?? `b${index}`}`} change={change} number={index + 1}
          active={active === index + 1} onFocus={() => focus(index + 1, false)}
          onSelect={(clientID) => { onSelect(clientID); dispatch(activateObject(clientID, null, null)); }} />)}
      </ul> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Không có thay đổi so với bản giao.")} />}
    </>}
  </div>;
}
