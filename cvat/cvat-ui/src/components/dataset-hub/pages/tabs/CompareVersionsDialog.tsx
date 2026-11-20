import { translate } from "i18n";
import { useEffect, useState } from "react";
import {
  Alert, Button, Empty, Modal, Space, Spin, Tag, Progress, Pagination,
} from "antd";
import { SwapOutlined } from "@ant-design/icons";
import { useDatasetVersions } from "../../api/useDatasetQueries";
import { startVersionComparison, getVersionComparison, retryVersionComparison } from "../../api/client";
import type {
  ComparisonTicket, ComparisonProgress, VersionImageChange, VersionImageChanges,
} from "../../api/types";
import LabelContent from "../workspace/LabelContent";
import ImageCanvas from "../workspace/ImageCanvas";
import AttributeChanges from "../workspace/AttributeChanges";
import { comparableLabels, compareLabels, labelObjects } from "../workspace/labelObjects";
import "../workspace/data-workspace.css";
import "./version-diff.css";

function ImageChanges({ item, before, after }: { item: VersionImageChange; before: string; after: string }): React
  .JSX.Element {
  const [selectedBefore, setSelectedBefore] = useState<string | null>(null);
  const [selectedAfter, setSelectedAfter] = useState<string | null>(null);
  const oldObjects = labelObjects(item.labels_before);
  const newObjects = labelObjects(item.labels_after);
  const changes = compareLabels(oldObjects, newObjects);
  const supported = comparableLabels([...item.labels_before, ...item.labels_after]);
  return <div className="hub-version-image-detail">
    <div className="hub-version-canvases" data-testid="version-diff-canvases">
      <section><h4>{before} · {oldObjects.length}{` ${translate("nhãn")}`}</h4>{item.kind === "added" ? <Empty description=
        {translate("Ảnh chưa có ở phiên bản này")} /> :
        <ImageCanvas item={item.image_before!} objects={oldObjects} selected={selectedBefore} onSelect={
          setSelectedBefore} />}</section>
      <section><h4>{after} · {newObjects.length}{` ${translate("nhãn")}`}</h4>{item.kind === "removed" ? <Empty description=
        {translate("Ảnh không còn ở phiên bản này")} /> :
        <ImageCanvas item={item.image_after!} objects={newObjects} selected={selectedAfter} onSelect={
          setSelectedAfter} />}</section>
    </div>
    {item.image_changed && item.kind === "modified" && <Tag color="blue">{translate("Nội dung ảnh đã thay đổi")}</Tag>}
    {supported ? <>
      <Space data-testid="version-label-change-counts"><Tag color="green">+{changes.filter((change) => change
        .kind === "added").length}{` ${translate("thêm")}`}</Tag>
      <Tag color="red">−{changes.filter((change) => change.kind === "removed").length}{` ${translate("xóa")}`}</Tag>
      <Tag color="gold">{changes.filter((change) => change.kind === "modified").length}{` ${translate("sửa")}`}</Tag></Space>
      <div className="hub-version-object-changes">{changes.map((change, index) => <div key={index}><button type="button"
        data-testid={`version-label-change-${index}`} onClick={() => {
          setSelectedBefore(change.before?.key ??
           null); setSelectedAfter(change.after?.key ?? null);
        }}>
        <Tag color={change.kind === "added" ? "green" : change.kind === "removed" ? "red" : "gold"}>{
          change.kind === "added" ? translate("Thêm") : change.kind === "removed" ? "Xóa" : "Sửa"}</Tag>
        <strong>{change.before?.category ?? change.after?.category}{change.before && change.after &&
           change.before.category !== change.after.category ? ` → ${change.after.category}` : ""}</strong>
        <span>{change.before?.data.text !== change.after?.data.text ? `${translate("Nội dung nhãn đã thay đổi ·")} ` : ""}{
          change.before?.bbox?.join(", ") ?? "—"} → {change.after?.bbox?.join(", ") ?? "—"}</span>
      </button>
      <AttributeChanges before={change.before} after={change.after} testId={`version-label-attributes-${index}`} />
      {change.before?.data.text !== change.after?.data.text && <div className="hub-version-content-pair"
        data-testid={`version-label-content-${index}`}>
        <section data-testid="version-label-content-before"><h4>{before}</h4>{change.before ? <LabelContent data={
          change.before.data} /> : <p>{translate("Chưa có nhãn")}</p>}</section>
        <section data-testid="version-label-content-after"><h4>{after}</h4>{change.after ? <LabelContent data={
          change.after.data} /> : <p>{translate("Đã xóa nhãn")}</p>}</section>
      </div>}
      </div>)}</div>
    </> : <Alert type="info" message={translate("Định dạng nhãn này hiển thị thay đổi qua dữ liệu gốc bên dưới.")} />}
    <details className="hub-version-raw"><summary>{translate("Dữ liệu nhãn trước / sau")}</summary><div>
      <pre>{JSON.stringify(item.labels_before.map((entry) => entry.label), null, 2)}</pre>
      <pre>{JSON.stringify(item.labels_after.map((entry) => entry.label), null, 2)}</pre>
    </div></details>
  </div>;
}

export default function CompareVersionsDialog({
  datasetId, versionA, versionB, onClose,
}: {
  datasetId: string; versionA: string | null; versionB: string | null; onClose: () => void;
}): React.JSX.Element {
  const [order, setOrder] = useState<[string | null, string | null]>([versionA, versionB]);
  const versionsQuery = useDatasetVersions(datasetId);
  const versions = versionsQuery.data?.map((entry) => entry.dataset_version) ?? [];
  const versionsError = versionsQuery.error?.message ?? null;
  const [ticket, setTicket] = useState<ComparisonTicket | null>(null);
  const [progress, setProgress] = useState<ComparisonProgress | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<VersionImageChanges | null>(null);
  const [items, setItems] = useState<VersionImageChange[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [before, after] = order;
  useEffect(() => {
    const controller = new AbortController();
    setTicket(null); setOffset(0); setLoading(true); setError(null); setItems([]); setPage(null); setSelected(null);
    setProgress(null);
    startVersionComparison(datasetId, before, after, controller.signal)
      .then((value) => { if (!controller.signal.aborted) setTicket(value); })
      .catch((reason: Error) => { if (!controller.signal.aborted) { setError(reason.message); setLoading(false); } });
    return () => controller.abort();
  }, [datasetId, before, after, refresh]);
  useEffect(() => {
    if (!ticket) return undefined;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    setLoading(true); setError(null);
    async function poll(): Promise<void> {
      try {
        const status = await getVersionComparison(datasetId, ticket!, offset, controller.signal);
        if (controller.signal.aborted) return;
        setProgress(status);
        if (status.error) throw new Error(status.error);
        if (status.result) {
          setPage(status.result); setItems(status.result.items);
          setSelected((status.result.items.find((item) => item.labels_changed) ??
             status.result.items[0])?.asset_id ?? null); setLoading(false);
        } else timer = setTimeout(() => { void poll(); }, 1000);
      } catch (reason) {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : String(reason));
          setLoading(false);
        }
      }
    }
    void poll();
    return () => { controller.abort(); if (timer !== undefined) clearTimeout(timer); };
  }, [datasetId, ticket, offset]);
  async function retry(): Promise<void> {
    try {
      if (ticket) await retryVersionComparison(datasetId, ticket);
      setRefresh((value) => value + 1);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }
  const activeItem = items.find((item) => item.asset_id === selected);
  return <Modal open width={1200} style={{ top: 24 }} title={translate("So sánh phiên bản")} getContainer={false}
    onCancel={onClose} footer={<Button onClick={onClose}>{translate("Đóng")}</Button>} className="hub-version-diff" data-testid=
      "version-diff-dialog">
    <div className="hub-version-diff-heading"><label>{translate("Từ phiên bản")}<select data-testid="version-diff-before" value={before ?? ""}
      onChange={(event) => setOrder([event.target.value || null, after])}>
      <option value="">{translate("Dataset rỗng")}</option>
      {versions.map((version) => <option key={version} value={version}>{version}</option>)}
    </select></label>
    <label>{translate("Đến phiên bản")}<select data-testid="version-diff-after" value={after ?? ""}
      onChange={(event) => setOrder([before, event.target.value || null])}>
      <option value="">{translate("Bản đang làm")}</option>
      {versions.map((version) => <option key={version} value={version}>{version}</option>)}
    </select></label>
    <Button icon={<SwapOutlined />} data-testid="version-diff-swap" disabled={loading || before === null ||
       after === null} onClick={() => setOrder([after, before])}>{translate("Đổi chiều")}</Button></div>
    {page && <Space wrap className="hub-version-diff-summary" data-testid="version-diff-summary">
      <Tag>{page.images_before} → {page.images_after}{` ${translate("ảnh")}`}</Tag>
      <Tag color="green">+{page.added_count}{` ${translate("ảnh")}`}</Tag><Tag color="red">−{page.removed_count}{` ${translate("ảnh")}`}</Tag>
      <Tag color="blue">{page.replaced_count}{` ${translate("ảnh thay nội dung")}`}</Tag>
      <Tag color="gold" data-testid="version-diff-label-total">{page.labels_changed_count}{` ${translate("ảnh sửa nhãn")}`}</Tag>
      <Tag data-testid="version-diff-metadata-total">{page.metadata_changed_count}{` ${translate("ảnh đổi thuộc tính")}`}</Tag>
      <span>{page.changed_count}{` ${translate("tệp khác biệt ·")} `}{page.labels_before} → {page.labels_after}{` ${translate("nhãn toàn bộ dataset")}`}</span>
    </Space>}
    {loading && progress && <div data-testid="version-diff-progress"><span>{`${translate("Đang lập chỉ mục toàn bộ ảnh và nhãn ·")} `}{
      progress.processed}/{progress.total}</span><Progress percent={progress.total ? Math.floor((progress.processed *
       100) / progress.total) : 0} /></div>}
    {versionsError && <Alert showIcon type="error" message={translate("Không tải được danh sách phiên bản")} description={
      versionsError} />}
    {error && <Alert showIcon type="error" message={error} action={<Button data-testid="version-diff-retry" onClick=
      {() => { void retry(); }}>{translate("Thử lại")}</Button>} />}
    <Spin spinning={loading}><div className="hub-version-diff-body">
      <nav aria-label={translate("Ảnh thay đổi giữa hai phiên bản")}>{items.map((item) => <button key={item.asset_id} type="button"
        data-testid={`version-diff-image-${item.image.content_sha256}`} aria-pressed={selected === item.asset_id}
        onClick={() => setSelected(item.asset_id)}><strong>{item.image.original_name}</strong>
        <Tag color={item.kind === "added" ? "green" : item.kind === "removed" ? "red" : "gold"}>{
          item.kind === "added" ? "Thêm ảnh" : item.kind === "removed" ? "Xóa ảnh" : item.image_changed ?
            "Sửa ảnh" : item.labels_changed ? "Sửa nhãn" : "Sửa thuộc tính ảnh"}</Tag></button>)}
      {page && page.changed_count > 30 && <Pagination size="small" simple current={(offset / 30) + 1} total={
        page.changed_count} pageSize={30} showSizeChanger={false} disabled={loading}
      onChange={(number) => setOffset((number - 1) * 30)} />}
      </nav>
      <main>{activeItem ? <ImageChanges key={`${before}-${after}-${activeItem.image.content_sha256}`} item={
        activeItem} before={before ?? "Dataset rỗng"} after={after ?? "Bản đang làm"} /> :
        !loading && !error && <Empty description={
          translate("Đã so sánh toàn bộ dataset. Không có thay đổi về ảnh, nhãn hoặc metadata.")} />}</main>
    </div></Spin>
  </Modal>;
}
