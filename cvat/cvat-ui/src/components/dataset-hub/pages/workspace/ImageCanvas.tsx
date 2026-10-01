import { useState, type CSSProperties } from "react";
import { Button, Alert } from "antd";
import { PlusOutlined, MinusOutlined, FullscreenOutlined } from "@ant-design/icons";
import type { AliasItem } from "../../api/types";
import type { LabelObject } from "./labelObjects";
import { categoryColor } from "./labelColors";

export default function ImageCanvas({ item, objects, selected, onSelect }: {
  item: Pick<AliasItem, "url" | "width" | "height" | "original_name">; objects: LabelObject[]; selected: string | null; onSelect: (key: string) => void;
}) {
  const [failed, setFailed] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [opacity, setOpacity] = useState(12);
  return <div className="hub-image-canvas" data-testid="image-label-canvas">
    {failed && <Alert type="error" message="Không tải được ảnh từ storage. Đóng và mở lại ảnh để tải lại." />}
    <div className="hub-image-zoom">
      <Button size="small" icon={<MinusOutlined />} aria-label="Thu nhỏ ảnh" data-testid="image-zoom-out" disabled={zoom <= 1} onClick={() => setZoom((value) => Math.max(1, value / 1.5))} />
      <span>{Math.round(zoom * 100)}%</span>
      <Button size="small" icon={<PlusOutlined />} aria-label="Phóng to ảnh" data-testid="image-zoom-in" disabled={zoom >= 8} onClick={() => setZoom((value) => Math.min(8, value * 1.5))} />
      <Button size="small" icon={<FullscreenOutlined />} aria-label="Vừa khung" data-testid="image-zoom-fit" onClick={() => setZoom(1)} />
    </div>
    <label className="hub-image-opacity">Độ đậm nền nhãn
      <input type="range" min={0} max={100} step={1} value={opacity} aria-label="Độ đậm nền nhãn"
        data-testid="image-label-opacity" onChange={(event) => setOpacity(Number(event.target.value))} />
      <output>{opacity}%</output>
    </label>
    <div className="hub-image-viewport"><svg style={{ width: `${zoom * 100}%`, height: `${zoom * 100}%` }} viewBox={`0 0 ${item.width} ${item.height}`} role="img" aria-label={`Ảnh ${item.original_name} và ${objects.length} nhãn`}>
      <image href={item.url} width={item.width} height={item.height} onError={() => setFailed(true)} />
      {objects.map((object, index) => <g key={object.key} data-testid={`image-overlay-${index}`}
        style={{ "--label-color": categoryColor(object.category), "--label-opacity": opacity / 100 } as CSSProperties}
        className={selected === object.key ? "selected" : ""} role="button" tabIndex={0}
        aria-label={`Chọn nhãn ${object.category} ${index + 1}`} aria-pressed={selected === object.key}
        onClick={() => onSelect(object.key)} onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect(object.key); }
        }}>
        <title>{object.category}</title>
        {object.polygons.length > 0 ? object.polygons.map((polygon, part) =>
          <polygon key={part} points={polygon.reduce<string[]>((pairs, value, point) => point % 2 === 0 ? [...pairs, `${value},${polygon[point + 1]}`] : pairs, []).join(" ")} />) :
          object.bbox && <rect x={object.bbox[0]} y={object.bbox[1]} width={object.bbox[2]} height={object.bbox[3]} />}
      </g>)}
    </svg></div>
  </div>;
}
