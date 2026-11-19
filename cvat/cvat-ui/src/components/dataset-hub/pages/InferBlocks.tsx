import { translate } from "i18n";
import { useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import {
  AutoComplete, Button, Input, InputNumber, Typography,
} from "antd";
import { DeleteOutlined } from "@ant-design/icons";
import AnnotationContent, { hasAnnotationHtml } from "components/common/annotation-content";
import type { PredictedRegion } from "../api/client";
import { reveal } from "./InferCanvas";
import type { Bbox, Region, Selection } from "./InferCanvas";
import { categoryColor } from "./workspace/labelColors";

// The labels HTML_LAYOUT_PROMPT asks for; other tasks may return any label, which stays selectable.
export const LAYOUT_LABELS = ["Title", "Section Header", "Header", "Footer", "Paragraph", "Table", "Barcode",
  "QR Code", "Signature", "Stamp", "Image"];

function Content({ text, raw = false }: { text: string | null; raw?: boolean }): React.JSX.Element {
  if (!text) return <p className="infer-block-empty">{translate("Không có nội dung")}</p>;
  if (raw) {
    return <div className="infer-block-raw-row"><pre className="infer-block-raw">{text}</pre>
      <Typography.Text copyable={{ text, tooltips: [translate("Sao chép HTML"), "Đã sao chép"] }} data-testid=
        "infer-block-copy" onClick={(event) => event.stopPropagation()} /></div>;
  }
  return hasAnnotationHtml(text) ? <AnnotationContent content={text} /> : <p>{text}</p>;
}

/** One card per block, linked to the canvas: a box click scrolls its card into view and flashes it. */
export default function InferBlocks<R extends Region>({
  regions, selection, onSelect, editable = false, onChange, raw = false,
}: {
  regions: R[]; selection: Selection; onSelect: (index: number | null) => void;
  editable?: boolean; onChange?: (regions: R[]) => void; raw?: boolean;
}): React.JSX.Element {
  const list = useRef<HTMLOListElement>(null);
  const [flash, setFlash] = useState<number | null>(null);
  useEffect(() => {
    if (selection.index === null || selection.from === "list") return undefined;
    // Only the panel scrolls, below its sticky header; the page and the image stay where they are.
    const card = list.current?.querySelector(`[data-block="${selection.index}"]`);
    const panel = list.current?.closest<HTMLElement>(".infer-side");
    if (card && panel) {
      reveal(card, panel, {
        topInset:
       panel.querySelector<HTMLElement>(":scope > .infer-inspector-head")?.offsetHeight ?? 0,
      });
    }
    setFlash(selection.index);
    const timer = window.setTimeout(() => setFlash(null), 1200);
    return () => window.clearTimeout(timer);
  }, [selection.seq]);
  const labels = [...new Set([...LAYOUT_LABELS, ...regions.map((region) => region.label)])];
  function update(index: number, change: Partial<PredictedRegion>): void {
    onChange?.(regions.map((region, position) => (position === index ? { ...region, ...change } : region)));
  }
  function setCorner(index: number, corner: number, value: number | null): void {
    if (value === null) return;
    const bbox = [...regions[index].bbox_2d!] as Bbox;
    bbox[corner] = Math.min(1000, Math.max(0, value));
    if (bbox[2] > bbox[0] && bbox[3] > bbox[1]) update(index, { bbox_2d: bbox });
  }
  if (!regions.length) {
    return <p className="infer-blocks-empty">{translate("Không có khối nào.")}{editable &&
     ` ${translate("Dùng “Vẽ box” trên ảnh để thêm.")}`}</p>;
  }
  return <ol className="infer-blocks" ref={list} data-testid="infer-blocks">
    {regions.map((region, index) => {
      const selected = index === selection.index;
      return <li key={index} data-block={index} data-testid={`infer-block-${index}`}
        className={`infer-block${selected ? " selected" : ""}${flash === index ? " flash" : ""}`}
        style={{ "--box-color": categoryColor(region.label) } as CSSProperties}>
        <button type="button" className="infer-block-head" aria-pressed={selected} onClick={() => onSelect(selected ? null : index)}>
          <span className="infer-block-number">{index + 1}</span>
          <strong>{region.label}</strong>
          <code>{region.geometry ?? region.bbox_2d?.map(Math.round).join(" ")}</code>
        </button>
        {region.attributes && region.attributes.length > 0 && <dl className="infer-block-attributes" aria-label={
          translate("Attributes")} data-testid={`infer-block-attributes-${index}`}>
          {region.attributes.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
        </dl>}
        {selected && editable ? <div className="infer-block-editor">
          <div className="infer-block-row">
            <label>{translate("Nhãn")}<AutoComplete value={region.label} options={labels.map((value) => ({ value }))} data-testid=
              "infer-block-label"
            filterOption={(input, option) => String(option?.value).toLowerCase().includes(input.toLowerCase())}
            onChange={(value: string) => update(index, { label: value.trim() || region.label })} /></label>
            <Button danger icon={<DeleteOutlined />} data-testid="infer-block-delete" aria-label={translate("Xoá khối")}
              onClick={() => { onChange?.(regions.filter((_, position) => position !== index)); onSelect(null); }}
            >{translate("Xoá")}</Button>
          </div>
          <div className="infer-block-bbox" role="group" aria-label={translate("Toạ độ 0–1000")}>
            {(["x0", "y0", "x1", "y1"] as const).map((name, corner) => <label key={name}>{name}
              <InputNumber size="small" min={0} max={1000} value={region.bbox_2d![corner]} onChange={(value) => setCorner(index, corner, value)} /></label>)}
          </div>
          <label>{translate("Nội dung (HTML)")}<Input.TextArea data-testid="infer-block-text" autoSize={{ minRows: 3, maxRows: 14 }
          } value={region.text ?? ""}
          onChange={(event) => update(index, { text: event.target.value || null })} /></label>
          <div className="infer-block-preview"><Content text={region.text} /></div>
        </div> : <div className={`infer-block-content${selected ? "" : " clipped"}`} role="button" tabIndex={0}
          aria-pressed={selected} onKeyDown={(event) => {
            if (event.target !== event.currentTarget) return;
            if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect(index); }
          }} onClick={() => onSelect(index)}
        ><Content text={region.text} raw={raw} /></div>}
      </li>;
    })}
  </ol>;
}
