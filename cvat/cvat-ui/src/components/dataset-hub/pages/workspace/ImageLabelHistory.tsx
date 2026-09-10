import { useEffect, useState } from "react";
import { Alert, Button, Empty, Spin, Tag } from "antd";
import { SwapOutlined } from "@ant-design/icons";
import { getImageWorkspace } from "../../api/client";
import type { AliasItem, ImageLabels, ImageRevision } from "../../api/types";
import ImageCanvas from "./ImageCanvas";
import { compareLabels, isRecord, labelObjects, type LabelObject } from "./labelObjects";

function revisionTitle(entry: ImageRevision): string {
  return `${new Date(entry.created_at).toLocaleString("vi-VN")} · ${entry.task} · ${entry.annotation_set_id.slice(0, 8)}`;
}

function previousRevision(history: ImageRevision[], id: string): string {
  const index = history.findIndex((entry) => entry.annotation_set_id === id);
  return history.slice(index + 1).find((entry) => entry.task === history[index]?.task)?.annotation_set_id ?? "";
}

function revisionObjects(labels: ImageLabels[]): LabelObject[] {
  if (labels.some((entry) => !isRecord(entry.label) || !Array.isArray(entry.label.annotations))) {
    throw new Error("Lần lưu này chưa hỗ trợ so sánh object. Chức năng so sánh hiện hỗ trợ nhãn COCO.");
  }
  return labelObjects(labels);
}

export default function ImageLabelHistory({ datasetId, item }: { datasetId: string; item: AliasItem }) {
  const [history, setHistory] = useState<ImageRevision[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState("");
  const [pair, setPair] = useState<{ before: LabelObject[]; after: LabelObject[] } | null>(null);
  const [selectedBefore, setSelectedBefore] = useState<string | null>(null);
  const [selectedAfter, setSelectedAfter] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [comparing, setComparing] = useState(false);

  useEffect(() => {
    let active = true;
    getImageWorkspace(datasetId, item.content_sha256, null, null, null).then((response) => {
      if (!active) return;
      setHistory(response.history); setCursor(response.history_cursor);
      const latest = response.history[0]?.annotation_set_id ?? "";
      setAfter(latest); setBefore(previousRevision(response.history, latest));
    }).catch((reason) => { if (active) setError(String(reason)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [datasetId, item.content_sha256]);

  useEffect(() => {
    let active = true;
    setPair(null); setCompareError(null); setSelectedBefore(null); setSelectedAfter(null);
    if (!after) return () => { active = false; };
    setComparing(true);
    Promise.all([
      before ? getImageWorkspace(datasetId, item.content_sha256, null, before, null) : Promise.resolve(null),
      getImageWorkspace(datasetId, item.content_sha256, null, after, null),
    ]).then(([oldRevision, newRevision]) => {
      const parsed = { before: oldRevision ? revisionObjects(oldRevision.labels) : [], after: revisionObjects(newRevision.labels) };
      if (active) setPair(parsed);
    }).catch((reason) => { if (active) setCompareError(String(reason)); })
      .finally(() => { if (active) setComparing(false); });
    return () => { active = false; };
  }, [datasetId, item.content_sha256, before, after]);

  async function moreHistory(): Promise<void> {
    if (!cursor) return;
    setLoading(true); setError(null);
    try {
      const response = await getImageWorkspace(datasetId, item.content_sha256, null, null, cursor);
      setHistory((entries) => [...entries, ...response.history]); setCursor(response.history_cursor);
    } catch (reason) { setError(String(reason)); }
    finally { setLoading(false); }
  }

  const afterEntry = history.find((entry) => entry.annotation_set_id === after);
  const beforeEntry = history.find((entry) => entry.annotation_set_id === before);
  const changes = pair && before ? compareLabels(pair.before, pair.after) : [];
  return <div className="hub-inspector-body">
    {pair ? before ? <div className="hub-image-comparison" data-testid="image-comparison-canvases">
      <div><strong>Trước · {beforeEntry && revisionTitle(beforeEntry)}</strong>
        <ImageCanvas item={item} objects={pair.before} selected={selectedBefore} onSelect={setSelectedBefore} /></div>
      <div><strong>Sau · {afterEntry && revisionTitle(afterEntry)}</strong>
        <ImageCanvas item={item} objects={pair.after} selected={selectedAfter} onSelect={setSelectedAfter} /></div>
    </div> : <ImageCanvas item={item} objects={pair.after} selected={selectedAfter} onSelect={setSelectedAfter} /> :
      <div className="hub-history-placeholder">{loading || comparing ? <Spin /> :
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={compareError || error ? "Không tải được lịch sử nhãn" : "Chưa có lần lưu nhãn"} />}</div>}
    <div className="hub-inspector-sidebar hub-image-diff">
      <p className="hub-history-hint">Đối chiếu hai lần lưu của ảnh · Chỉ xem</p>
      {error && <Alert type="error" message="Không tải được lịch sử nhãn" description={error} />}
      <label htmlFor="image-history-after">Lần lưu sau</label>
      <select id="image-history-after" data-testid="image-history-after" value={after} disabled={history.length === 0}
        onChange={(event) => { setAfter(event.target.value); setBefore(previousRevision(history, event.target.value)); }}>
        {!after && <option value="">Chưa có lần lưu</option>}
        {history.map((entry) => <option key={entry.annotation_set_id} value={entry.annotation_set_id}>{revisionTitle(entry)}</option>)}
      </select>
      {afterEntry && <p className="hub-history-actor">Ghi nhận bởi {afterEntry.created_by} · {afterEntry.source_system}</p>}
      <label htmlFor="image-history-before">So với lần lưu</label>
      <select id="image-history-before" data-testid="image-history-before" value={before} disabled={!after}
        onChange={(event) => setBefore(event.target.value)}>
        <option value="">Chọn lần lưu để so sánh…</option>
        {history.filter((entry) => entry.task === afterEntry?.task && entry.annotation_set_id !== after).map((entry) =>
          <option key={entry.annotation_set_id} value={entry.annotation_set_id}>{revisionTitle(entry)}</option>)}
      </select>
      {beforeEntry && <p className="hub-history-actor">Ghi nhận bởi {beforeEntry.created_by} · {beforeEntry.source_system}</p>}
      <div className="hub-history-actions">
        <Button size="small" icon={<SwapOutlined />} data-testid="image-history-swap" disabled={!before || !after || comparing}
          onClick={() => { setBefore(after); setAfter(before); }}>Đảo chiều</Button>
        {cursor && <Button size="small" data-testid="image-history-more" loading={loading} onClick={() => void moreHistory()}>Tải lần lưu cũ hơn</Button>}
      </div>
      {!before && after && <p className="hub-history-hint">Đang xem một lần lưu. Chọn thêm một mốc cùng tác vụ để xem thay đổi.</p>}
      {compareError && <Alert type="error" message="Không đọc được lần lưu nhãn" description={compareError} />}
      {comparing && <Spin />}
      {pair && before && <><div className="hub-diff-counts" data-testid="image-history-counts">
        <Tag color="green">+{changes.filter((change) => change.kind === "added").length} thêm</Tag>
        <Tag color="red">−{changes.filter((change) => change.kind === "removed").length} xóa</Tag>
        <Tag color="gold">{changes.filter((change) => change.kind === "modified").length} sửa</Tag>
      </div>
        {changes.length === 0 && <p data-testid="image-diff-empty">Nhãn không thay đổi giữa hai lần lưu.</p>}
        {changes.map((change, index) => <div className={`hub-label-change ${change.kind}`} key={index} data-testid={`image-change-${index}`}>
          <button type="button" className="hub-history-change" data-testid={`image-history-change-${index}`}
            onClick={() => { setSelectedBefore(change.before?.key ?? null); setSelectedAfter(change.after?.key ?? null); }}>
            {change.kind === "added" ? "Thêm" : change.kind === "removed" ? "Xóa" : "Sửa"} · {change.after?.category ?? change.before?.category}
          </button>
          {change.before && <div className="hub-diff-before">Trước · {change.before.bbox?.join(", ") ?? change.before.geometry}</div>}
          {change.after && <div className="hub-diff-after">Sau · {change.after.bbox?.join(", ") ?? change.after.geometry}</div>}
          <details><summary>Nội dung thay đổi</summary>
            {change.before && <pre className="hub-diff-before">{JSON.stringify(change.before.data, null, 2)}</pre>}
            {change.after && <pre className="hub-diff-after">{JSON.stringify(change.after.data, null, 2)}</pre>}
          </details>
        </div>)}
      </>}
    </div>
  </div>;
}
