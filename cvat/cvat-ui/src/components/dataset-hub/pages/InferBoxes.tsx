import { useState } from "react";
import type { PredictedRegion } from "../api/client";
import ImageCanvas from "./workspace/ImageCanvas";
import type { LabelObject } from "./workspace/labelObjects";
import { categoryColor } from "./workspace/labelColors";
import "./workspace/data-workspace.css";

export type InferImage = { url: string; width: number; height: number; original_name: string };

export default function InferBoxes({ image, regions }: { image: InferImage; regions: PredictedRegion[] }) {
  const [selected, setSelected] = useState<string | null>(null);
  const objects: LabelObject[] = regions.map((region, index) => ({
    key: String(index), identity: null, category: region.label, task: "inference", polygons: [], geometry: "BBox",
    bbox: [region.bbox_2d[0] * image.width / 1000, region.bbox_2d[1] * image.height / 1000,
      (region.bbox_2d[2] - region.bbox_2d[0]) * image.width / 1000, (region.bbox_2d[3] - region.bbox_2d[1]) * image.height / 1000],
    data: { bbox_2d: region.bbox_2d, text: region.text },
  }));
  return <div className="infer-boxes" data-testid="infer-boxes">
    <ImageCanvas item={image} objects={objects} selected={selected} onSelect={setSelected} />
    <div className="hub-object-list">
      <strong>{regions.length} box · {image.width} × {image.height}</strong>
      {!regions.length && <p>Model trả về danh sách rỗng, không tìm thấy vùng.</p>}
      {regions.map((region, index) => <button type="button" key={index} data-testid={`infer-box-${index}`}
        className={selected === String(index) ? "selected" : ""} aria-pressed={selected === String(index)}
        onClick={() => setSelected(String(index))}>
        <span style={{ color: categoryColor(region.label) }}>{index + 1}. {region.label}</span>
        <code>{region.bbox_2d.join(", ")}</code>
        {region.text && <p>{region.text}</p>}
      </button>)}
    </div>
  </div>;
}
