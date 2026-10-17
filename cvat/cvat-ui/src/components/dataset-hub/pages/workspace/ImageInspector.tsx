import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCurrentUser } from "../../api/useCurrentUser";
import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Modal, Segmented, Spin, Tabs, Tag, Tooltip } from "antd";
import { CodeOutlined, DeleteOutlined, EditOutlined, ReloadOutlined, LeftOutlined, RightOutlined } from "@ant-design/icons";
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
import KieFields from "./KieFields";
import { fieldsFromLabels, isKieLabel, kieBoxObjects, kieBoxes, kieLabelObjects, kieLeafCount } from "./kie";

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
  const [panel, setPanel] = useState<"blocks" | "kie" | null>(null);
  const [width, startResize] = useSideWidth("dh-inspector-width", 560);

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
  // Stored KIE labels (COCO document_annotation, one key per label) are fields too, not parsing blocks.
  const parsing = useMemo(() => objects.filter((object) => !isKieLabel(object)), [objects]);
  const labelKie = useMemo(() => objects.filter(isKieLabel), [objects]);
  const synthetic = pageSynthetic(item);
  // The pusher stores the document's KIE answer on page 1 only; field locations (kie_boxes) ride on every page.
  const syntheticKie = synthetic !== null && synthetic.fields !== undefined && typeof synthetic.fields === "object" && synthetic.fields !== null;
  const kieFields = useMemo(() => syntheticKie ? synthetic.fields : labelKie.length > 0 ? fieldsFromLabels(labelKie) : undefined,
    [syntheticKie, synthetic?.fields, labelKie]);
  const kie = kieFields !== undefined;
  const kieElsewhere = synthetic !== null && !kie && synthetic.truth !== "parsing" && synthetic.page > 1;
  const kieCount = kie ? kieLeafCount(kieFields) : 0;
  // Parsing blocks and KIE fields share the side panel: a switch when the page has both, otherwise whichever exists.
  const both = kie && parsing.length > 0;
  const activePanel = panel ?? "blocks";
  const showKie = kie && (!both || activePanel === "kie");
  const boxes = useMemo(() => kieBoxes(synthetic?.kie_boxes), [synthetic?.kie_boxes]);
  const kieObjects = useMemo(() => syntheticKie && boxes ? kieBoxObjects(boxes, synthetic.fields, item.width, item.height, synthetic.schema)
    : kieLabelObjects(labelKie, kieFields),
  [syntheticKie, boxes, synthetic?.fields, synthetic?.schema, labelKie, kieFields, item.width, item.height]);
  // The canvas draws the panel's own boxes: parsing blocks, or the KIE field locations (none when the page has no locations).
  const canvasObjects = showKie ? kieObjects : parsing;
  const [selection, select] = useObjectSelection(canvasObjects, selected, setSelected);
  const regions = useMemo(() => parsing.map((object) => labelRegion(object, item.width, item.height)), [parsing, item.width, item.height]);
  const previousObjects = useRef<LabelObject[]>([]);
  const error = actionError ?? workspaceQuery.error?.message;
  const loading = workspaceQuery.isFetching;
  useEffect(() => {
    const previous = previousObjects.current;
    setSelected((key) => {
      if (canvasObjects.some((object) => object.key === key)) return key;
      const identity = previous.find((object) => object.key === key)?.identity;
      return identity ? canvasObjects.find((object) => object.identity === identity)?.key ?? null : null;
    });
    previousObjects.current = canvasObjects;
  }, [canvasObjects]);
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
    {removing && <UpdateDatasetDialog datasetId={datasetId} removeHash={item.content_sha256}
      onClose={() => setRemoving(false)} onUpdated={() => { onClose(); onUpdated(); }} />}
    {tab === "history" ? <ImageLabelHistory key={refresh} datasetId={datasetId} item={item} /> :
      <div className="hub-inspector-workspace" style={{ "--infer-side": `${width}px` } as CSSProperties}>
        <ImageCanvas item={item} objects={canvasObjects} selected={selected} onSelect={setSelected} />
        <div className="infer-resizer" role="separator" aria-orientation="vertical" aria-label="Kéo để đổi độ rộng" onPointerDown={startResize} />
        <aside className="infer-side" aria-label="Nhãn của ảnh">
          <div className="infer-inspector-head"><div className="infer-inspector-title">
            {both ? <Segmented size="small" value={activePanel} data-testid="image-panel" aria-label="Nội dung bên phải"
              options={[{ value: "blocks", label: <span className="hub-panel parsing">Parsing · {parsing.length}</span> },
                { value: "kie", label: <span className="hub-panel kie">KIE · {kieCount}</span> }]}
              onChange={(value) => { setSelected(null); setPanel(value as "blocks" | "kie"); }} />
              : <small>{kie ? <><span className="hub-panel kie">KIE</span> · {kieCount} trường</> : <><span className="hub-panel parsing">Parsing</span> · {parsing.length} nhãn</>}
                {kieElsewhere ? " · KIE ở trang 1" : ""}</small>}
            <Tooltip title={side === "raw" ? "Đang xem raw · bấm để xem bản hiển thị" : "Đang xem bản hiển thị · bấm để xem raw (HTML / JSON)"}>
              <Button size="small" className="hub-raw-toggle" type={side === "raw" ? "primary" : "default"} icon={<CodeOutlined />}
                aria-pressed={side === "raw"} aria-label="Raw / Rendered" data-testid="image-side-view"
                onClick={() => setSide(side === "raw" ? "rendered" : "raw")}>{side === "raw" ? "Raw" : "Rendered"}</Button></Tooltip>
          </div></div>
          {workspaceQuery.isPending ? <Spin /> : <>
            {parsing.length === 0 && !kie && <p className="infer-blocks-empty">{data && data.labels.length > 0 ? "Bản nhãn đã được lưu. Xem dữ liệu nhãn đã lưu bên dưới." : kieElsewhere ? "Trường KIE của mẫu này nằm ở trang 1." : "Chưa có nhãn được lưu"}</p>}
            {parsing.length > 0 && !showKie && <InferBlocks regions={regions} selection={selection} onSelect={select("list")} raw={side === "raw"} />}
            {showKie && <KieFields fields={kieFields} schema={synthetic?.schema} raw={side === "raw"}
              objects={kieObjects} selection={selection} onSelect={select("list")} />}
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
