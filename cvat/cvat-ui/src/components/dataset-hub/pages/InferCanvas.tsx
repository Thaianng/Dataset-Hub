import { formatMessage, translate } from "i18n";
import { useEffect, useRef, useState } from "react";
import type { CSSProperties, PointerEvent as ReactPointerEvent, ReactNode } from "react";
import { Button, Tooltip } from "antd";
import {
  BorderOutlined, ExpandOutlined, EyeInvisibleOutlined, EyeOutlined, MinusOutlined, NumberOutlined, PlusOutlined,
  BgColorsOutlined,
} from "@ant-design/icons";
import type { PredictedRegion } from "../api/client";
import { categoryColor } from "./workspace/labelColors";

export type Bbox = PredictedRegion["bbox_2d"];
/**
 * What the canvas and block list need from a region. PredictedRegion satisfies it; dataset labels map onto it
 * with pixels scaled to 0-1000.
 */
export type Region = { label: string; bbox_2d: Bbox | null; text: string | null; polygons?: number[][]; geometry?:
string; number?: number;
/** Stored labels only: custom CVAT attributes as [name, display value] rows. */
attributes?: [string, string][] };
// Who moved the selection decides what scrolls: a box click scrolls the list, a list click scrolls the image.
export type Selection = { index: number | null; from: "canvas" | "list" | "key"; seq: number };
export const NO_SELECTION: Selection = { index: null, from: "key", seq: 0 };

type Drag = { mode: "move" | "resize" | "draw"; index: number; handle: string; start: [number, number]; origin:
Bbox; moved: boolean };

const HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"] as const;
const MIN_SIZE = 4;
const ZOOMS = { min: 0.25, max: 6, step: 1.25 };
const clamp = (value: number, low: number, high: number): number => Math.min(high, Math.max(low, value));
const round = (value: number): number => Math.round(value * 10) / 10;

function dragged(drag: Drag, point: [number, number]): Bbox {
  const [x0, y0, x1, y1] = drag.origin;
  if (drag.mode === "draw") {
    const [sx, sy] = drag.start;
    return [Math.min(sx, point[0]), Math.min(sy, point[1]), Math.max(sx, point[0]), Math.max(sy,
      point[1])].map(round) as Bbox;
  }
  const dx = point[0] - drag.start[0];
  const dy = point[1] - drag.start[1];
  if (drag.mode === "move") {
    const mx = clamp(dx, -x0, 1000 - x1);
    const my = clamp(dy, -y0, 1000 - y1);
    return [x0 + mx, y0 + my, x1 + mx, y1 + my].map(round) as Bbox;
  }
  let [a, b, c, d] = drag.origin;
  if (drag.handle.includes("w")) a = clamp(x0 + dx, 0, x1 - MIN_SIZE);
  if (drag.handle.includes("e")) c = clamp(x1 + dx, x0 + MIN_SIZE, 1000);
  if (drag.handle.includes("n")) b = clamp(y0 + dy, 0, y1 - MIN_SIZE);
  if (drag.handle.includes("s")) d = clamp(y1 + dy, y0 + MIN_SIZE, 1000);
  return [a, b, c, d].map(round) as Bbox;
}

/**
 * Scroll `container` alone so `element` comes into view: centred when it fits, aligned to the top when it is taller.
 * Element.scrollIntoView would also scroll the page and every other ancestor, pushing the image out of sight.
 */
export function reveal(element: Element, container: HTMLElement, { topInset = 0, onlyIfHidden = false } = {}): void {
  const box = element.getBoundingClientRect();
  const view = container.getBoundingClientRect();
  const top = view.top + topInset;
  const height = view.height - topInset;
  const hidden = box.top < top || box.bottom > view.bottom || box.left < view.left || box.right > view.right;
  if (onlyIfHidden && !hidden) return;
  const offset = (start: number, size: number, from: number, room: number): number => (size > room - 16 ? start -
     from - 8 : start - from - (room - size) / 2);
  const left = box.left < view.left || box.right > view.right ? offset(box.left, box.width, view.left, view.width) : 0;
  container.scrollBy({ top: offset(box.top, box.height, top, height), left, behavior: "smooth" });
}

/** Image with its 0-1000 boxes as percent-positioned overlays, so zoom needs no recalculation. */
export default function InferCanvas<R extends Region>({
  url, alt, regions, selection, onSelect, editable = false, onChange, newLabel = "Paragraph",
  toolbar, children, onError,
}: {
  url: string; alt: string; regions: R[]; selection: Selection; onSelect: (index: number | null) => void;
  editable?: boolean; onChange?: (regions: R[]) => void; newLabel?: string; toolbar?: ReactNode; children?:
  ReactNode; onError?: () => void;
}): React.JSX.Element {
  const viewport = useRef<HTMLDivElement>(null);
  const page = useRef<HTMLDivElement>(null);
  const [aspect, setAspect] = useState(0);
  const [fit, setFit] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [boxes, setBoxes] = useState(true);
  const [numbers, setNumbers] = useState(true);
  const [dim, setDim] = useState(false);
  const [opacity, setOpacity] = useState(12);
  const [drawing, setDrawing] = useState(false);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [draft, setDraft] = useState<Bbox | null>(null);

  useEffect(() => { setZoom(1); setDrawing(false); setDrag(null); setDraft(null); }, [url]);
  useEffect(() => {
    // Fit = the page fills the width (tall pages scroll); zoom is relative to that.
    const element = viewport.current;
    if (!element || !aspect) return undefined;
    const measure = (): void => setFit(Math.max(120, element.clientWidth - 32));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [aspect]);
  useEffect(() => {
    const element = viewport.current;
    if (!element) return undefined;
    const wheel = (event: WheelEvent): void => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      setZoom((value) => clamp(event.deltaY < 0 ? value * ZOOMS.step : value / ZOOMS.step, ZOOMS.min, ZOOMS.max));
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, []);
  useEffect(() => {
    if (selection.index === null || selection.from === "canvas") return;
    const box = page.current?.querySelector(`[data-index="${selection.index}"]`);
    if (box && viewport.current) reveal(box, viewport.current, { onlyIfHidden: true });
  }, [selection.seq]);
  useEffect(() => {
    if (!drawing) return undefined;
    const escape = (event: KeyboardEvent): void => { if (event.key === "Escape") setDrawing(false); };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [drawing]);

  function point(event: ReactPointerEvent): [number, number] {
    const rect = page.current!.getBoundingClientRect();
    return [clamp(((event.clientX - rect.left) / rect.width) * 1000, 0, 1000), clamp(((event.clientY -
       rect.top) / rect.height) * 1000, 0, 1000)];
  }
  function down(event: ReactPointerEvent<HTMLDivElement>): void {
    if (event.button !== 0) return;
    const target = event.target as HTMLElement;
    const handle = target.closest<HTMLElement>("[data-handle]");
    const box = target.closest<HTMLElement>("[data-index]");
    const start = point(event);
    let next: Drag | null = null;
    if (editable && drawing) {
      next = {
        mode: "draw", index: -1, handle: "", start, origin: [...start, ...start] as Bbox, moved: false,
      };
    } else if (editable && handle && box) {
      const index = Number(box.dataset.index);
      next = {
        mode: "resize", index, handle: handle.dataset.handle!, start, origin: regions[index].bbox_2d!, moved: false,
      };
    } else if (box) {
      const index = Number(box.dataset.index);
      onSelect(index);
      if (editable && index === selection.index) {
        next = {
          mode: "move", index, handle: "", start, origin: regions[index].bbox_2d!, moved: false,
        };
      }
    } else onSelect(null);
    if (next) {
      event.currentTarget.setPointerCapture(event.pointerId); setDrag(next); setDraft(null);
      event.preventDefault();
    }
  }
  function move(event: ReactPointerEvent<HTMLDivElement>): void {
    if (!drag) return;
    const next = dragged(drag, point(event));
    if (!drag.moved) setDrag({ ...drag, moved: true });
    setDraft(next);
  }
  function up(): void {
    if (!drag) return;
    const box = draft;
    setDrag(null); setDraft(null);
    if (!box || !drag.moved || !onChange) return;
    if (drag.mode === "draw") {
      setDrawing(false);
      if (box[2] - box[0] < MIN_SIZE || box[3] - box[1] < MIN_SIZE) return;
      onChange([...regions, { label: newLabel, bbox_2d: box, text: null } as R]);
      onSelect(regions.length);
      return;
    }
    onChange(regions.map((region, index) => (index === drag.index ? { ...region, bbox_2d: box } : region)));
  }

  const width = fit * zoom;
  const shown = regions.map((region, index) => (drag && draft && drag.mode !== "draw" && index === drag.index ?
    draft : region.bbox_2d));
  return <div className="infer-canvas" data-testid="infer-canvas" style={{
    "--box-opacity":
     `${opacity}%`,
  } as CSSProperties}>
    <div className="infer-canvas-toolbar">
      {toolbar}
      <span className="infer-canvas-spacer" />
      <div className="infer-zoom" role="group" aria-label={translate("Thu phóng")}>
        <Button size="small" icon={<MinusOutlined />} aria-label={translate("Thu nhỏ")} data-testid="infer-zoom-out" disabled={
          zoom <= ZOOMS.min}
        onClick={() => setZoom((value) => clamp(value / ZOOMS.step, ZOOMS.min, ZOOMS.max))} />
        <span className="infer-zoom-value">{Math.round(zoom * 100)}%</span>
        <Button size="small" icon={<PlusOutlined />} aria-label={translate("Phóng to")} data-testid="infer-zoom-in" disabled={
          zoom >= ZOOMS.max}
        onClick={() => setZoom((value) => clamp(value * ZOOMS.step, ZOOMS.min, ZOOMS.max))} />
        <Tooltip title={translate("Vừa khung")}><Button size="small" icon={<ExpandOutlined />} aria-label={translate("Vừa khung")}
          data-testid="infer-zoom-fit" onClick={() => setZoom(1)} /></Tooltip>
      </div>
      <Tooltip title={boxes ? translate("Ẩn box") : translate("Hiện box")}><Button size="small" type={boxes ? "primary" : "default"} icon=
        {boxes ? <EyeOutlined /> : <EyeInvisibleOutlined />}
      data-testid="infer-boxes-toggle" aria-pressed={boxes} aria-label={translate("Hiện box")} onClick={() => setBoxes(!boxes)}
      /></Tooltip>
      <Tooltip title={translate("Hiện số thứ tự")}><Button size="small" type={numbers ? "primary" : "default"} icon={
        <NumberOutlined />} disabled={!boxes}
      aria-pressed={numbers} aria-label={translate("Hiện số thứ tự")} onClick={() => setNumbers(!numbers)} /></Tooltip>
      <Tooltip title={translate("Làm mờ các box khác khi chọn")}><Button size="small" type={dim ? "primary" : "default"} icon={
        <BgColorsOutlined />} disabled={!boxes}
      aria-pressed={dim} aria-label={translate("Làm mờ các box khác")} onClick={() => setDim(!dim)} /></Tooltip>
      {editable && <Tooltip title={translate("Kéo trên ảnh để vẽ box mới (Esc để huỷ)")}><Button size="small" type={drawing ?
        "primary" : "default"}
      icon={<BorderOutlined />} data-testid="infer-draw" aria-pressed={drawing} onClick={() => {
        setDrawing(!drawing); setBoxes(true);
      }}>{translate("Vẽ box")}</Button></Tooltip>}
    </div>
    <div className="infer-canvas-viewport" ref={viewport}>
      <div className="infer-canvas-page" ref={page} style={{
        width: width || undefined,
        aspectRatio: aspect ||
         undefined,
      }}>
        <img src={url} alt={alt} draggable={false} onError={onError} onLoad={(event) => {
          const image = event.currentTarget; setAspect(image.naturalWidth / image.naturalHeight);
        }} />
        {!!aspect && <div className={`infer-overlay${drawing ? " drawing" : ""}${drag ? " dragging" : ""}`}
          data-testid="infer-overlay"
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => {
            setDrag(null);
            setDraft(null);
          }}>
          {boxes && regions.some((region) => region.polygons?.length) && <svg className="infer-polygons" viewBox=
            "0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">
            {regions.flatMap((region, index) => (region.polygons ?? []).map((polygon, part) => <polygon key={
              `${index}-${part}`} points={polygon.join(" ")}
            className={index === selection.index ? "selected" : dim && selection.index !== null ? "dimmed" : ""}
            style={{ "--box-color": categoryColor(region.label) } as CSSProperties} />))}
          </svg>}
          {boxes && regions.map((region, index) => {
            const box = shown[index];
            if (!box) return null;
            const [x0, y0, x1, y1] = box;
            const selected = index === selection.index;
            const style = {
              left: `${x0 / 10}%`,
              top: `${y0 / 10}%`,
              width: `${(x1 - x0) / 10}%`,
              height: `${(y1 - y0) / 10}%`,
              "--box-color": categoryColor(region.label),
            } as CSSProperties;
            return <div key={index} data-index={index} data-testid={`infer-box-${index}`} title={`${region.number ??
               index + 1}. ${region.label}`} role="button" aria-pressed={selected}
            tabIndex={0} aria-label={formatMessage("Chọn nhãn {0} {1}", [String(region.label), String(region.number ?? index + 1)])} onKeyDown={
              (event) => {
                if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect(index); }
              }}
            className={`infer-box${selected ? " selected" : ""}${dim && selection.index !== null && !selected ?
              " dimmed" : ""}${editable && selected ? " editable" : ""}`}
            style={style}>
              {numbers && <span className="infer-box-number">{region.number ?? index + 1}</span>}
              {editable && selected && HANDLES.map((handle) => <i key={handle} data-handle={handle} className={
                `infer-handle ${handle}`} />)}
            </div>;
          })}
          {drag?.mode === "draw" && draft && <div className="infer-box drawing-box" style={{
            left: `${draft[0] / 10}%`,
            top: `${draft[1] / 10}%`,
            width: `${(draft[2] - draft[0]) / 10}%`,
            height: `${(draft[3] - draft[1]) / 10}%`,
          }} />}
        </div>}
      </div>
      {children}
    </div>
    <label className="infer-canvas-opacity">{translate("Độ đậm nền nhãn")}<input type="range" min={0} max={100} step={1} value={opacity} data-testid="infer-label-opacity"
      onChange={(event) => setOpacity(Number(event.target.value))} />
    <output>{opacity}%</output>
    </label>
  </div>;
}

/** Drag handle between the image and a right-hand panel; the width is remembered per browser. */
export function useSideWidth(key: string, initial: number): [number, (event: ReactPointerEvent<HTMLElement>) => void] {
  const [width, setWidth] = useState(() => {
    try { const saved = Number(localStorage.getItem(key)); return saved >= 280 ? saved : initial; } catch {
      return initial;
    }
  });
  function start(event: ReactPointerEvent<HTMLElement>): void {
    event.preventDefault();
    const origin = event.clientX;
    const from = width;
    let latest = from;
    document.body.classList.add("infer-resizing");
    const moveTo = (move: PointerEvent): void => {
      latest = clamp(from - (move.clientX - origin), 280, Math.min(1100, window.innerWidth * 0.7));
      setWidth(latest);
    };
    const stop = (): void => {
      document.body.classList.remove("infer-resizing");
      window.removeEventListener("pointermove", moveTo);
      window.removeEventListener("pointerup", stop);
      try { localStorage.setItem(key, String(Math.round(latest))); } catch { /* Chỉ mất phần ghi nhớ. */ }
    };
    window.addEventListener("pointermove", moveTo);
    window.addEventListener("pointerup", stop);
  }
  return [width, start];
}
