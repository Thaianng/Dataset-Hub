import { useEffect, useState } from "react";
import { Alert, Button, Empty, Modal, Spin, Tabs, Tag } from "antd";
import { EditOutlined, ReloadOutlined, LeftOutlined, RightOutlined } from "@ant-design/icons";
import { getImageWorkspace, reviewAnnotationSet } from "../../api/client";
import type { AliasItem, ImageWorkspace, VersionResponse } from "../../api/types";
import ImageCanvas from "./ImageCanvas";
import LabelContent from "./LabelContent";
import ImageLabelHistory from "./ImageLabelHistory";
import UpdateDatasetDialog from "./UpdateDatasetDialog";
import { categoryColor } from "./labelColors";
import { labelObjects, LabelObject } from "./labelObjects";

export default function ImageInspector({ datasetId, item, version: initialVersion, versions, onClose, onPrevious, onNext, onAssignment, onUpdated }: {
  datasetId: string; item: AliasItem; version: string | null; versions: VersionResponse[];
  onClose: () => void; onPrevious: (() => void) | null; onNext: (() => void) | null; onAssignment: () => void; onUpdated: () => void;
}) {
  const [removing, setRemoving] = useState(false);
  const [version, setVersion] = useState<string | null>(initialVersion);
  const [data, setData] = useState<ImageWorkspace | null>(null);
  const [objects, setObjects] = useState<LabelObject[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState("labels");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [reviewing, setReviewing] = useState(false);

  useEffect(() => {
    if (tab !== "labels") return;
    let active = true;
    let running = false;
    let knownObjects: LabelObject[] = [];
    setLoading(true); setError(null); setData(null); setObjects([]); setSelected(null);
    async function load(): Promise<void> {
      if (running) return;
      running = true;
      try {
        const response = await getImageWorkspace(datasetId, item.content_sha256, version, null, null);
        const parsed = labelObjects(response.labels);
        if (active) {
          const previousObjects = knownObjects;
          setSelected((previousKey) => {
            if (parsed.some((object) => object.key === previousKey)) return previousKey;
            const previousObject = previousObjects.find((object) => object.key === previousKey);
            return previousObject?.identity ? parsed.find((object) => object.identity === previousObject.identity)?.key ?? null : null;
          });
          knownObjects = parsed;
          setData(response);
          setObjects(parsed); setError(null);
        }
      } catch (reason) { if (active) setError(String(reason)); }
      finally { running = false; if (active) setLoading(false); }
    }
    void load();
    const timer = version === null && tab === "labels" ? window.setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, 5000) : null;
    return () => { active = false; if (timer !== null) window.clearInterval(timer); };
  }, [datasetId, item.content_sha256, version, tab, refresh]);

  useEffect(() => {
    const reload = (): void => { if (version === null && tab === "labels") setRefresh((value) => value + 1); };
    window.addEventListener("focus", reload);
    return () => window.removeEventListener("focus", reload);
  }, [version, tab]);

  async function reviewImported(id: string, decision: "accepted" | "rejected"): Promise<void> {
    setReviewing(true); setError(null);
    try { await reviewAnnotationSet(id, decision); setRefresh((value) => value + 1); }
    catch (reason) { setError(String(reason)); }
    finally { setReviewing(false); }
  }

  const selectedTitle = tab === "history" ? "Lịch sử nhãn" : version ?? "Bản đang làm";
  const selectedObject = objects.find((object) => object.key === selected);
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
              setData(null); setObjects([]); setSelected(null);
              setVersion(event.target.value || null);
            }}>
            <option value="">Bản đang làm</option>
            {versions.map((entry) => <option key={entry.dataset_version} value={entry.dataset_version}>{entry.dataset_version}</option>)}
          </select>
        </label>}</div>
      <div>
        {tab === "labels" && data?.can_edit && <Button danger data-testid="image-remove" onClick={() => setRemoving(true)}>Xóa ảnh</Button>}
        <Button icon={<ReloadOutlined />} data-testid="image-refresh" onClick={() => setRefresh((value) => value + 1)} loading={tab === "labels" && loading}>Làm mới</Button>
        {tab === "labels" && data?.can_edit && data.edit_targets.map((target) => <Button key={target.job_id} type="primary" icon={<EditOutlined />}
          data-testid={`image-edit-${target.job_id}`} href={target.url} target="_blank" rel="noopener noreferrer">
          Chỉnh sửa{data.edit_targets.length > 1 ? ` · ${target.task}` : ""}</Button>)}
        {tab === "labels" && data?.can_edit && data.edit_targets.length === 0 && <Button data-testid="image-assign" onClick={onAssignment}>Phân công để gán nhãn</Button>}
      </div>
    </div>
    {tab === "labels" && error && <Alert type="error" showIcon message="Không tải được chi tiết nhãn" description={error} />}
    {tab === "labels" && version && <div className="hub-inspector-readonly">Phiên bản đã chốt · Chỉ xem · Nhãn giữ nguyên tại thời điểm tạo phiên bản</div>}
    <Tabs className="hub-inspector-tabs" activeKey={tab} onChange={setTab} items={[
      { key: "labels", label: <span data-testid="image-tab-labels">Nhãn ({objects.length})</span> },
      { key: "history", label: <span data-testid="image-tab-history">Lịch sử nhãn</span> },
    ]} />
    {removing && <UpdateDatasetDialog datasetId={datasetId} removeHash={item.content_sha256}
      onClose={() => setRemoving(false)} onUpdated={() => { onClose(); onUpdated(); }} />}
    {tab === "history" ? <ImageLabelHistory key={refresh} datasetId={datasetId} item={item} /> :
      <div className="hub-inspector-body">
        <ImageCanvas item={item} objects={objects} selected={selected} onSelect={setSelected} />
        <div className="hub-inspector-sidebar">
          {loading ? <Spin /> : <>
            {objects.length === 0 && data?.labels.length === 0 && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Chưa có nhãn được lưu" />}
            {objects.length === 0 && data !== null && data.labels.length > 0 && <p>Bản nhãn đã được lưu. Xem nội dung bên dưới để kiểm tra dữ liệu.</p>}
            <div className="hub-object-list">{objects.map((object, index) => <button type="button" key={object.key}
              data-testid={`image-object-${index}`} className={selected === object.key ? "selected" : ""}
              onClick={() => setSelected(object.key)} aria-pressed={selected === object.key}>
              <span className="hub-object-number" style={{ color: categoryColor(object.category), border: `1px solid ${categoryColor(object.category)}`, background: "white" }}>{index + 1}</span><strong>{object.category}</strong><small>{object.geometry}</small>
            </button>)}</div>
            {selectedObject && <div className="hub-object-properties" data-testid="image-object-details"><strong>{selectedObject.category}</strong>
              {selectedObject.bbox && <p>x {selectedObject.bbox[0]} · y {selectedObject.bbox[1]} · w {selectedObject.bbox[2]} · h {selectedObject.bbox[3]}</p>}
              <LabelContent data={selectedObject.data} /></div>}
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
        </div>
      </div>}
  </Modal>;
}
