import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCurrentUser } from "../../api/useCurrentUser";
import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Empty, Modal, Spin, Tabs, Tag } from "antd";
import { DeleteOutlined, EditOutlined, ReloadOutlined, LeftOutlined, RightOutlined } from "@ant-design/icons";
import { getImageWorkspace, reviewAnnotationSet } from "../../api/client";
import type { AliasItem, VersionResponse } from "../../api/types";
import ImageCanvas from "./ImageCanvas";
import LabelContent, { LabelValue } from "./LabelContent";
import ImageLabelHistory from "./ImageLabelHistory";
import UpdateDatasetDialog from "./UpdateDatasetDialog";
import { categoryColor } from "./labelColors";
import { labelObjects, LabelObject } from "./labelObjects";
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
      <div className="hub-inspector-body hub-inspector-labels">
        <ImageCanvas item={item} objects={objects} selected={selected} onSelect={setSelected} />
        <div className="hub-inspector-sidebar">
          {workspaceQuery.isPending ? <Spin /> : <>
            {objects.length === 0 && data?.labels.length === 0 && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Chưa có nhãn được lưu" />}
            {objects.length === 0 && data && data.labels.length > 0 && <p>Bản nhãn đã được lưu. Xem nội dung bên dưới để kiểm tra dữ liệu.</p>}
            <div className="hub-object-list">{objects.map((object, index) => <div key={object.key}
              className={`hub-object-item${selected === object.key ? " selected" : ""}`} data-testid={`image-object-row-${index}`}>
              <button type="button" data-testid={`image-object-${index}`} className="hub-object-header"
              onClick={() => setSelected(object.key)} aria-pressed={selected === object.key}>
              <span className="hub-object-number" style={{ color: categoryColor(object.category), border: `1px solid ${categoryColor(object.category)}`, background: "white" }}>{index + 1}</span><strong>{object.category}</strong><small>{object.geometry}</small>
              </button>
              {selected === object.key ? <div className="hub-object-details" data-testid="image-object-details">
                <LabelContent data={object.data} />
                {object.bbox && <p>x {object.bbox[0]} · y {object.bbox[1]} · w {object.bbox[2]} · h {object.bbox[3]}</p>}
              </div> : <LabelValue data={object.data} />}
            </div>)}</div>
            {data && data.labels.length > 0 && <details className="hub-label-source"><summary>Dữ liệu nhãn đã lưu</summary>
              {data.labels.map((label) => <div key={label.annotation_set_id}><strong>{label.task} · {label.annotation_format}</strong>
                <p>{label.review_status === "accepted" ? "Đã duyệt" : "Chưa duyệt"}</p>
                {data.can_edit && label.source_system !== "cvat" && <div>
                  <p>Thao tác duyệt áp dụng cho toàn bộ bộ nhãn nhập này.</p>
                  <Button size="small" loading={reviewing} disabled={label.review_status === "accepted"} onClick={() => void reviewImported(label.annotation_set_id, "accepted")}>Duyệt bộ nhãn</Button>
                  <Button size="small" loading={reviewing} onClick={() => void reviewImported(label.annotation_set_id, "rejected")}>Từ chối bộ nhãn</Button>
                </div>}
                <pre>{JSON.stringify(label.label, null, 2)}</pre></div>)}</details>}

          </>}
          {synthetic && <SyntheticSection synthetic={synthetic} />}
        </div>
      </div>}
  </Modal>;
}
