import { useQuery, useQueryClient } from "@tanstack/react-query";
import "components/common/annotation-view-switch.scss";
import { useCurrentUser } from "../../api/useCurrentUser";
import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Modal, Segmented, Spin, Tabs, Tag } from "antd";
import { DeleteOutlined, EditOutlined, ReloadOutlined, LeftOutlined, RightOutlined } from "@ant-design/icons";
import { getImageWorkspace, reviewAnnotationSet } from "../../api/client";
import type { AliasItem, VersionResponse } from "../../api/types";
import ImageCanvas, { useObjectSelection } from "./ImageCanvas";
import ImageLabelHistory from "./ImageLabelHistory";
import UpdateDatasetDialog from "./UpdateDatasetDialog";
import InferBlocks from "../InferBlocks";
import { useSideWidth } from "../InferCanvas";
import type { CSSProperties } from "react";
import { labelObjects, labelRegion, LabelObject } from "./labelObjects";
import { pageSynthetic, type SyntheticPage } from "./synthetic";

// Thông tin sinh dữ liệu của trang synthetic (attrs.synthetic), không cần gọi API thêm.
function SyntheticSection({ synthetic }: { synthetic: SyntheticPage }) {
  const ops = Object.entries(synthetic.degradation_ops ?? {});
  return <div className="hub-object-properties" data-testid="image-synthetic"><strong>Thông tin tổng hợp</strong>
    <p>{synthetic.form} · {synthetic.sample} · trang {synthetic.page}/{synthetic.pages} · truth {synthetic.truth}{synthetic.profile ? ` · profile ${synthetic.profile}` : ""}</p>
    <div className="hub-synthetic-chips">
      {synthetic.degradations.map((name) => <Tag key={name} color="purple">{name}</Tag>)}
      {synthetic.warp && <Tag color="gold">geometry warp</Tag>}
      {synthetic.characteristics.map((name) => <Tag key={name} color="cyan">{name}</Tag>)}
      {synthetic.exhibits.filter((name) => !synthetic.characteristics.includes(name)).map((name) => <Tag key={name} color="cyan">{name} (exhibit)</Tag>)}
      {synthetic.degradations.length === 0 && !synthetic.warp && <Tag>trang sạch</Tag>}
    </div>
    {ops.length > 0 ? <table className="hub-synthetic-ops"><tbody>{ops.map(([key, value]) => <tr key={key}><td>{key}</td><td>{JSON.stringify(value)}</td></tr>)}</tbody></table>
      : <p>{synthetic.skipped ? "Tài liệu được giữ sạch (không degradation)." : "Không có tham số degradation cho trang này."}</p>}
    {synthetic.augraphy_profile && <p>augraphy profile {synthetic.augraphy_profile}</p>}
    {synthetic.blocks && <details><summary>Khối bố cục ({synthetic.blocks.length})</summary><pre>{JSON.stringify(synthetic.blocks, null, 2)}</pre></details>}
    {synthetic.fields !== undefined && <details><summary>Trường KIE</summary><pre>{JSON.stringify(synthetic.fields, null, 2)}</pre></details>}
  </div>;
}

export default function ImageInspector({ datasetId, item, version: initialVersion, versions, onClose, onPrevious, onNext, onAssignment, onUpdated }: {
  datasetId: string; item: AliasItem; version: string | null; versions: VersionResponse[];
  onClose: () => void; onPrevious: (() => void) | null; onNext: (() => void) | null; onAssignment: () => void; onUpdated: () => void;
}) {
  const [removing, setRemoving] = useState(false);
  const [version, setVersion] = useState<string | null>(initialVersion);
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState("labels");
  const [actionError, setError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [reviewing, setReviewing] = useState(false);
  const [side, setSide] = useState<"rendered" | "raw">("rendered");
  const [width, startResize] = useSideWidth("dh-inspector-width", 720);

  const user = useCurrentUser();
  const client = useQueryClient();
  const scope = ["dataset", user?.user_id, datasetId];
  const workspaceQuery = useQuery({
    queryKey: [...scope, "image-workspace", item.content_sha256, version],
    queryFn: async ({ signal }) => {
      const workspace = await getImageWorkspace(datasetId, item.content_sha256, version, null, null, signal);
      return { ...workspace, objects: labelObjects(workspace.labels) };
    },
    enabled: tab === "labels",
    staleTime: version === null ? 0 : 30_000,
    gcTime: version === null ? 0 : 120_000,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const data = workspaceQuery.data;
  const objects = useMemo(() => data?.objects ?? [], [data]);
  const [selection, select] = useObjectSelection(objects, selected, setSelected);
  // Raw shows the stored label object per card, where the Infer page shows the model text.
  const regions = useMemo(() => objects.map((object) => {
    const region = labelRegion(object, item.width, item.height);
    return side === "raw" ? { ...region, text: JSON.stringify(object.data, null, 2) } : region;
  }), [objects, item.width, item.height, side]);
  const previousObjects = useRef<LabelObject[]>([]);
  const error = actionError ?? workspaceQuery.error?.message;
  const loading = workspaceQuery.isFetching;
  useEffect(() => {
    const previous = previousObjects.current;
    setSelected((key) => {
      if (objects.some((object) => object.key === key)) return key;
      const identity = previous.find((object) => object.key === key)?.identity;
      return identity ? objects.find((object) => object.identity === identity)?.key ?? null : null;
    });
    previousObjects.current = objects;
  }, [objects]);
  useEffect(() => { setSelected(null); setError(null); }, [datasetId, item.content_sha256, version]);
  function refreshImage(): void {
    setError(null);
    setRefresh((value) => value + 1);
    void client.invalidateQueries({ queryKey: scope });
  }

  async function reviewImported(id: string, decision: "accepted" | "rejected"): Promise<void> {
    setReviewing(true); setError(null);
    try { await reviewAnnotationSet(id, decision); refreshImage(); onUpdated(); }
    catch (reason) { setError(String(reason)); }
    finally { setReviewing(false); }
  }

  const selectedTitle = tab === "history" ? "Lịch sử nhãn" : version ?? "Bản đang làm";
  const synthetic = pageSynthetic(item);
  return <Modal open getContainer={false} footer={null} onCancel={onClose} width="94vw" style={{ top: 24 }}
    className="hub-image-inspector" title={<div className="hub-inspector-title"><strong>{item.original_name}</strong>
      <Tag>{selectedTitle}</Tag></div>}>
    <div className="hub-inspector-toolbar">
      <div><Button icon={<LeftOutlined />} aria-label="Ảnh trước" data-testid="image-previous" disabled={onPrevious === null} onClick={() => onPrevious?.()} />
        <Button icon={<RightOutlined />} aria-label="Ảnh sau" data-testid="image-next" disabled={onNext === null} onClick={() => onNext?.()} />
        <span>{item.width} × {item.height}</span>
        {tab === "labels" && <label className="hub-image-version">Phiên bản
          <select aria-label="Phiên bản nhãn" data-testid="image-view-version" value={version ?? ""}
            onChange={(event) => {
              setSelected(null);
              setVersion(event.target.value || null);
            }}>
            <option value="">Bản đang làm</option>
            {versions.map((entry) => <option key={entry.dataset_version} value={entry.dataset_version}>{entry.dataset_version}</option>)}
          </select>
        </label>}</div>
      <div>
        {tab === "labels" && data?.can_edit && <Button danger icon={<DeleteOutlined />} data-testid="image-remove" onClick={() => setRemoving(true)}>Xóa ảnh</Button>}
        <Button icon={<ReloadOutlined />} data-testid="image-refresh" onClick={refreshImage} loading={tab === "labels" && loading}>Làm mới</Button>
        {tab === "labels" && data?.can_edit && data.edit_targets.map((target) => <Button key={target.job_id} type="primary" icon={<EditOutlined />}
          data-testid={`image-edit-${target.job_id}`} href={target.url} target="_blank" rel="noopener noreferrer">
          Chỉnh sửa{data.edit_targets.length > 1 ? ` · ${target.task}` : ""}</Button>)}
        {tab === "labels" && data?.can_edit && data.edit_targets.length === 0 && <Button data-testid="image-assign" onClick={onAssignment}>Phân công để gán nhãn</Button>}
      </div>
    </div>
    {tab === "labels" && error && <Alert type="error" showIcon data-testid="image-label-error" message="Không tải được chi tiết nhãn" description={error} />}
    {tab === "labels" && version && <div className="hub-inspector-readonly">Phiên bản đã chốt · Chỉ xem · Nhãn giữ nguyên tại thời điểm tạo phiên bản</div>}
    <Tabs className="hub-inspector-tabs" activeKey={tab} onChange={setTab} items={[
      { key: "labels", label: <span data-testid="image-tab-labels">Nhãn ({objects.length})</span> },
      { key: "history", label: <span data-testid="image-tab-history">Lịch sử nhãn</span> },
    ]} />
    {removing && <UpdateDatasetDialog datasetId={datasetId} removeHashes={[item.content_sha256]}
      onClose={() => setRemoving(false)} onUpdated={() => { onClose(); onUpdated(); }} />}
    {tab === "history" ? <ImageLabelHistory key={refresh} datasetId={datasetId} item={item} /> :
      <div className="hub-inspector-workspace" style={{ "--infer-side": `${width}px` } as CSSProperties}>
        <ImageCanvas item={item} objects={objects} selected={selected} onSelect={setSelected} />
        <div className="infer-resizer" role="separator" aria-orientation="vertical" aria-label="Kéo để đổi độ rộng" onPointerDown={startResize} />
        <aside className="infer-side" aria-label="Nhãn của ảnh">
          <div className="infer-inspector-head"><div className="infer-inspector-title">
            <Segmented className="cvat-annotation-view-switch" size="small" value={side} data-testid="image-side-view" aria-label="Cách hiển thị nhãn"
              options={[{ value: "rendered", label: <span data-testid="image-side-rendered">Hiển thị</span> }, { value: "raw", label: <span data-testid="image-side-raw">Raw</span> }]} onChange={(value) => setSide(value as "rendered" | "raw")} />
            <small>{objects.length} nhãn</small>
          </div></div>
          {workspaceQuery.isPending ? <Spin /> : <>
            {objects.length === 0 && <p className="infer-blocks-empty">{data && data.labels.length > 0 ? "Bản nhãn đã được lưu. Xem dữ liệu nhãn đã lưu bên dưới." : "Chưa có nhãn được lưu"}</p>}
            {objects.length > 0 && <InferBlocks regions={regions} selection={selection} onSelect={select("list")} raw={side === "raw"} />}
            <div className="hub-inspector-extra">
            {data && data.labels.length > 0 && <details className="hub-label-source"><summary>Dữ liệu nhãn đã lưu</summary>
              {data.labels.map((label) => <div key={label.annotation_set_id}><strong>{label.task} · {label.annotation_format}</strong>
                <p>{label.review_status === "accepted" ? "Đã duyệt" : "Chưa duyệt"}</p>
                {data.can_edit && label.source_system !== "cvat" && <div>
                  <p>Thao tác duyệt áp dụng cho toàn bộ bộ nhãn nhập này.</p>
                  <Button size="small" loading={reviewing} disabled={label.review_status === "accepted"} onClick={() => void reviewImported(label.annotation_set_id, "accepted")}>Duyệt bộ nhãn</Button>
                  <Button size="small" loading={reviewing} onClick={() => void reviewImported(label.annotation_set_id, "rejected")}>Từ chối bộ nhãn</Button>
                </div>}
                <pre>{JSON.stringify(label.label, null, 2)}</pre></div>)}</details>}
            {synthetic && <SyntheticSection synthetic={synthetic} />}
            </div>
          </>}
        </aside>
      </div>}
  </Modal>;
}
