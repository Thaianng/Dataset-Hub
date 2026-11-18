import { formatMessage, translate } from "i18n";
import {
  useEffect, useMemo, useRef, useState,
} from "react";
import { Alert } from "antd";
import type { AliasItem } from "../../api/types";
import InferCanvas, { NO_SELECTION } from "../InferCanvas";
import type { Selection } from "../InferCanvas";
import { labelRegion, type LabelObject } from "./labelObjects";
import "../infer.css";

/**
 * The Infer canvas/list selection, driven by an object key so a refetch can carry the choice over by identity.
 * Returns the selection plus a selector per origin: the origin decides which side scrolls (see Selection).
 */
export function useObjectSelection(objects: LabelObject[], selected: string | null, onSelect: (key: string |
   null) => void):
[Selection, (from: Selection["from"]) => (index: number | null) => void] {
  const [selection, setSelection] = useState<Selection>(NO_SELECTION);
  const origin = useRef<Selection["from"]>("key");
  useEffect(() => {
    const found = objects.findIndex((object) => object.key === selected);
    const index = found < 0 ? null : found;
    setSelection((previous) => (previous.index === index && origin.current === "key" ? previous : {
      index,
      from:
       origin.current,
      seq: previous.seq + 1,
    }));
    origin.current = "key";
  }, [objects, selected]);
  const select = (from: Selection["from"]) => (index: number | null): void => {
    origin.current = from;
    onSelect(index === null ? null : objects[index].key);
  };
  return [selection, select];
}

/** Stored labels on the Infer canvas: pixel boxes and polygons scaled to 0-1000, same zoom and number/dim toggles. */
export default function ImageCanvas({
  item, objects, selected, onSelect,
}: {
  item: Pick<AliasItem, "url" | "width" | "height" | "original_name">; objects: LabelObject[]; selected: string |
     null; onSelect: (key: string | null) => void;
}): React.JSX.Element {
  const [failed, setFailed] = useState(false);
  const [selection, select] = useObjectSelection(objects, selected, onSelect);
  const regions = useMemo(() => objects.map((object) => labelRegion(object, item.width, item.height)), [objects,
    item.width, item.height]);
  useEffect(() => setFailed(false), [item.url]);
  return <div className="hub-image-canvas" data-testid="image-label-canvas">
    <InferCanvas url={item.url} alt={formatMessage("Ảnh {0} và {1} nhãn", [String(item.original_name), String(objects.length)])} regions={regions}
      selection={selection}
      onSelect={select("canvas")} onError={() => setFailed(true)}>
      {failed && <Alert type="error" showIcon message=
        {translate("Không tải được ảnh từ storage. Đóng và mở lại ảnh để tải lại.")} />}
    </InferCanvas>
  </div>;
}
