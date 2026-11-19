import { intlLocale } from "i18n/language";
import { translate } from "i18n";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  Alert, Button, Empty, Spin, Tag,
} from "antd";
import { SwapOutlined } from "@ant-design/icons";
import { imageHistoryOptions, imageRevisionOptions } from "../../api/imageQueries";
import { useCurrentUser } from "../../api/useCurrentUser";
import type { AliasItem, ImageLabels, ImageRevision } from "../../api/types";
import AttributeChanges from "./AttributeChanges";
import ImageCanvas from "./ImageCanvas";
import {
  comparableLabels, compareLabels, isRecord, labelObjects, type LabelObject,
} from "./labelObjects";

function revisionTitle(entry: ImageRevision): string {
  return `${new Date(entry.created_at).toLocaleString(intlLocale)} · ${entry.task} · ${entry.annotation_set_id.slice(0,
    8)}`;
}

function previousRevision(history: ImageRevision[], id: string): string {
  const index = history.findIndex((entry) => entry.annotation_set_id === id);
  return history.slice(index + 1).find((entry) => entry.task === history[index]?.task)?.annotation_set_id ?? "";
}

function revisionObjects(labels: ImageLabels[]): LabelObject[] {
  if (!comparableLabels(labels) || labels.some((entry) => entry.annotation_format === "coco" &&
    (!isRecord(entry.label) || !Array.isArray(entry.label.annotations)))) {
    throw new Error(translate("Lần lưu này chưa hỗ trợ so sánh object. Chức năng so sánh hỗ trợ nhãn COCO và bản ghi phân loại, OCR, VQA."));
  }
  return labelObjects(labels);
}

export default function ImageLabelHistory({ datasetId, item }: { datasetId: string; item: AliasItem }): React.JSX
  .Element {
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState("");
  const [selectedBefore, setSelectedBefore] = useState<string | null>(null);
  const [selectedAfter, setSelectedAfter] = useState<string | null>(null);
  const user = useCurrentUser();
  const client = useQueryClient();
  const scope = ["dataset", user?.user_id, datasetId];
  const historyQuery = useInfiniteQuery(imageHistoryOptions(scope, datasetId, item.content_sha256));
  const history = historyQuery.data?.pages.flatMap((page) => page.history) ?? [];
  const cursor = historyQuery.hasNextPage;
  const loading = historyQuery.isFetching;
  const error = historyQuery.error?.message;
  const beforeQuery = useQuery({
    ...imageRevisionOptions(scope, datasetId, item.content_sha256, before),
    enabled: before !== "",
    select: revisionObjects,
  });
  const afterQuery = useQuery({
    ...imageRevisionOptions(scope, datasetId, item.content_sha256, after),
    enabled: after !== "",
    select: revisionObjects,
  });
  const comparing = beforeQuery.isFetching || afterQuery.isFetching;
  const compareError = beforeQuery.error?.message ?? afterQuery.error?.message;
  const pair = afterQuery.isSuccess && (!before || beforeQuery.isSuccess) ?
    { before: beforeQuery.data ?? [], after: afterQuery.data } : null;

  useEffect(() => {
    const entries = historyQuery.data?.pages.flatMap((page) => page.history) ?? [];
    if (entries.length && !entries.some((entry) => entry.annotation_set_id === after)) {
      const latest = entries[0].annotation_set_id;
      setAfter(latest);
      setBefore(previousRevision(entries, latest));
    } else if (before && !entries.some((entry) => entry.annotation_set_id === before)) {
      setBefore("");
    }
  }, [historyQuery.data, after, before]);
  useEffect(() => { setSelectedBefore(null); setSelectedAfter(null); }, [before, after]);

  const afterEntry = history.find((entry) => entry.annotation_set_id === after);
  const beforeEntry = history.find((entry) => entry.annotation_set_id === before);
  const changes = pair && before ? compareLabels(pair.before, pair.after) : [];
  return <div className="hub-inspector-body">
    {pair ? before ? <div className="hub-image-comparison" data-testid="image-comparison-canvases">
      <div><strong>{`${translate("Trước ·")} `}{beforeEntry && revisionTitle(beforeEntry)}</strong>
        <ImageCanvas item={item} objects={pair.before} selected={selectedBefore} onSelect={setSelectedBefore} /></div>
      <div><strong>{`${translate("Sau ·")} `}{afterEntry && revisionTitle(afterEntry)}</strong>
        <ImageCanvas item={item} objects={pair.after} selected={selectedAfter} onSelect={setSelectedAfter} /></div>
    </div> : <ImageCanvas item={item} objects={pair.after} selected={selectedAfter} onSelect={setSelectedAfter} /> :
      <div className="hub-history-placeholder">{loading || comparing ? <Spin /> :
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={compareError || error ?
          translate("Không tải được lịch sử nhãn") : translate("Chưa có lần lưu nhãn")} />}</div>}
    <div className="hub-inspector-sidebar hub-image-diff">
      <p className="hub-history-hint">{translate("Đối chiếu hai lần lưu của ảnh · Chỉ xem")}</p>
      {error && <Alert type="error" message={translate("Không tải được lịch sử nhãn")} description={error} />}
      <label htmlFor="image-history-after">{translate("Lần lưu sau")}</label>
      <select id="image-history-after" data-testid="image-history-after" value={after} disabled={history.length === 0}
        onChange={(event) => {
          setAfter(event.target.value); setBefore(previousRevision(history,
            event.target.value));
        }}>
        {!after && <option value="">{translate("Chưa có lần lưu")}</option>}
        {history.map((entry) => <option key={entry.annotation_set_id} value={entry.annotation_set_id}>{
          revisionTitle(entry)}</option>)}
      </select>
      {afterEntry && <p className="hub-history-actor">{`${translate("Ghi nhận bởi")} `}{afterEntry.created_by} · {
        afterEntry.source_system}</p>}
      <label htmlFor="image-history-before">{translate("So với lần lưu")}</label>
      <select id="image-history-before" data-testid="image-history-before" value={before} disabled={!after}
        onChange={(event) => setBefore(event.target.value)}>
        <option value="">{translate("Chọn lần lưu để so sánh…")}</option>
        {history.filter((entry) => entry.task === afterEntry?.task &&
           entry.annotation_set_id !== after).map((entry) => <option key={entry.annotation_set_id} value={
          entry.annotation_set_id}>{revisionTitle(entry)}</option>)}
      </select>
      {beforeEntry && <p className="hub-history-actor">{`${translate("Ghi nhận bởi")} `}{beforeEntry.created_by} · {
        beforeEntry.source_system}</p>}
      <div className="hub-history-actions">
        {historyQuery.data?.pageParams[0] && <Button size="small" data-testid="image-history-first" disabled={
          loading} onClick={() => {
          void client.resetQueries({ queryKey: [...scope, "image-history", item.content_sha256] });
        }}>{translate("Về lần lưu mới nhất")}</Button>}
        <Button size="small" icon={<SwapOutlined />} data-testid="image-history-swap" disabled={!before || !after ||
           comparing}
        onClick={() => { setBefore(after); setAfter(before); }}>{translate("Đảo chiều")}</Button>
        {cursor && <Button size="small" data-testid="image-history-more" loading={loading} onClick={() => {
          void historyQuery.fetchNextPage();
        }}>{translate("Tải lần lưu cũ hơn")}</Button>}
      </div>
      {!before && after && <p className=
        "hub-history-hint">{translate("Đang xem một lần lưu. Chọn thêm một mốc cùng tác vụ để xem thay đổi.")}</p>}
      {compareError && <Alert type="error" message={translate("Không đọc được lần lưu nhãn")} description={compareError} />}
      {comparing && <Spin />}
      {pair && before && <><div className="hub-diff-counts" data-testid="image-history-counts">
        <Tag color="green">+{changes.filter((change) => change.kind === "added").length}{` ${translate("thêm")}`}</Tag>
        <Tag color="red">−{changes.filter((change) => change.kind === "removed").length}{` ${translate("xóa")}`}</Tag>
        <Tag color="gold">{changes.filter((change) => change.kind === "modified").length}{` ${translate("sửa")}`}</Tag>
      </div>
      {changes.length === 0 && <p data-testid="image-diff-empty">{translate("Nhãn không thay đổi giữa hai lần lưu.")}</p>}
      {changes.map((change, index) => <div className={`hub-label-change ${change.kind}`} key={index} data-testid={
        `image-change-${index}`}>
        <button type="button" className="hub-history-change" data-testid={`image-history-change-${index}`}
          onClick={() => {
            setSelectedBefore(change.before?.key ?? null); setSelectedAfter(change.after?.key ??
             null);
          }}>
          {change.kind === "added" ? translate("Thêm") : change.kind === "removed" ? "Xóa" : "Sửa"} · {
            change.after?.category ?? change.before?.category}
        </button>
        {change.before && <div className="hub-diff-before">{`${translate("Trước ·")} `}{change.before.bbox?.join(", ") ??
           change.before.geometry}</div>}
        {change.after && <div className="hub-diff-after">{`${translate("Sau ·")} `}{change.after.bbox?.join(", ") ??
           change.after.geometry}</div>}
        <AttributeChanges before={change.before} after={change.after} testId={`image-change-attributes-${index}`} />
        <details><summary>{translate("Nội dung thay đổi")}</summary>
          {change.before && <pre className="hub-diff-before">{JSON.stringify(change.before.data, null, 2)}</pre>}
          {change.after && <pre className="hub-diff-after">{JSON.stringify(change.after.data, null, 2)}</pre>}
        </details>
      </div>)}
      </>}
    </div>
  </div>;
}
