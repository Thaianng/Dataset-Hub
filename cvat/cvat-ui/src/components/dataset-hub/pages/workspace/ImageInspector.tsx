import { formatMessage, translate } from "i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import "components/common/annotation-view-switch.scss";
import {
  useEffect, useMemo, useRef, useState,
} from "react";
import {
  Alert, Button, Modal, Segmented, Spin, Tabs, Tag,
} from "antd";
import {
  DeleteOutlined, EditOutlined, ReloadOutlined, LeftOutlined, RightOutlined,
} from "@ant-design/icons";
import type { CSSProperties } from "react";
import { useCurrentUser } from "../../api/useCurrentUser";
import { getImageWorkspace, reviewAnnotationSet } from "../../api/client";
import type { AliasItem, VersionResponse } from "../../api/types";
import ImageCanvas, { useObjectSelection } from "./ImageCanvas";
import ImageLabelHistory from "./ImageLabelHistory";
import UpdateDatasetDialog from "./UpdateDatasetDialog";
import InferBlocks from "../InferBlocks";
import { useSideWidth } from "../InferCanvas";
import { labelObjects, labelRegion, LabelObject } from "./labelObjects";
import { pageSynthetic, type SyntheticPage } from "./synthetic";
import KieFields from "./KieFields";
import {
  fieldsFromLabels, isKieLabel, kieBoxKey, kieBoxObjects, kieBoxes, kieLabelObjects, kieLeafCount,
} from "./kie";
import { customLayout, useDocumentPages } from "./documentPages";
import DocumentKie, { documentAnswers } from "./DocumentKie";

// Thông tin sinh dữ liệu của trang synthetic (attrs.synthetic), không cần gọi API thêm.
function SyntheticSection({ synthetic }: { synthetic: SyntheticPage }): React.JSX.Element {
  const ops = Object.entries(synthetic.degradation_ops ?? {});
  return <div className="hub-object-properties" data-testid="image-synthetic"><strong>{translate("Thông tin tổng hợp")}</strong>
    <p>{synthetic.form} · {synthetic.sample}{` ${translate("· trang")} `}{synthetic.page}/{synthetic.pages}{` ${translate("· truth")} `}{synthetic.truth}{
      synthetic.profile ? formatMessage("· profile {0}", [String(synthetic.profile)]) : ""}</p>
    <div className="hub-synthetic-chips">
      {synthetic.degradations.map((name) => <Tag key={name} color="purple">{name}</Tag>)}
      {synthetic.warp && <Tag color="gold">{translate("geometry warp")}</Tag>}
      {synthetic.characteristics.map((name) => <Tag key={name} color="cyan">{name}</Tag>)}
      {synthetic.exhibits.filter((name) => !synthetic.characteristics.includes(name)).map((name) => <Tag key={name}
        color="cyan">{name} (exhibit)</Tag>)}
      {synthetic.degradations.length === 0 && !synthetic.warp && <Tag>{translate("trang sạch")}</Tag>}
    </div>
    {ops.length > 0 ? <table className="hub-synthetic-ops"><tbody>{ops.map(([key, value]) => <tr key={key}><td>{
      key}</td><td>{JSON.stringify(value)}</td></tr>)}</tbody></table> :
      <p>{synthetic.skipped ? translate("Tài liệu được giữ sạch (không degradation).") :
        translate("Không có tham số degradation cho trang này.")}</p>}
    {synthetic.augraphy_profile && <p>{`${translate("augraphy profile")} `}{synthetic.augraphy_profile}</p>}
    {synthetic.blocks && <details><summary>{translate("Khối bố cục (")}{synthetic.blocks.length})</summary><pre>{
      JSON.stringify(synthetic.blocks, null, 2)}</pre></details>}
  </div>;
}

export default function ImageInspector({
  datasetId, item: listItem, version: initialVersion, versions, onClose, onPrevious, onNext, onAssignment, onUpdated,
}: {
  datasetId: string; item: AliasItem; version: string | null; versions: VersionResponse[];
  onClose: () => void; onPrevious: (() => void) | null; onNext: (() => void) | null; onAssignment: () => void;
  onUpdated: () => void;
}): React.JSX.Element {
  const [removing, setRemoving] = useState(false);
  const [version, setVersion] = useState<string | null>(initialVersion);
  const [selected, setSelected] = useState<string | null>(null);
  // A multi-page document: the thumbnails open another page of the same document inside this inspector; the
  // list arrows still move through the list.
  const [pageItem, setPageItem] = useState<AliasItem | null>(null);
  useEffect(() => setPageItem(null), [listItem.content_sha256]);
  const item = pageItem !== null && pageItem.content_sha256 !== listItem.content_sha256 ? pageItem : listItem;
  const pages = useDocumentPages(datasetId, item);
  const pageIndex = pages.findIndex((entry) => entry.content_sha256 === item.content_sha256);
  // A field clicked on another page: open that page, then select its box once the page's objects exist.
  const pending = useRef<string | null>(null);
  const [tab, setTab] = useState("labels");
  const [actionError, setError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [reviewing, setReviewing] = useState(false);
  const [side, setSide] = useState<"rendered" | "raw">("rendered");
  const [panel, setPanel] = useState<"blocks" | "kie" | null>(null);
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
  const { data } = workspaceQuery;
  const objects = useMemo(() => data?.objects ?? [], [data]);
  const documentId = customLayout(item)?.id ?? null;
  const shared = useMemo(() => documentAnswers(data?.labels ?? [], documentId), [data, documentId]);
  // Stored KIE labels (COCO document_annotation, one key per label) are fields too, not parsing blocks.
  const parsing = useMemo(() => objects.filter((object) => !isKieLabel(object)), [objects]);
  const labelKie = useMemo(() => objects.filter(isKieLabel), [objects]);
  const synthetic = pageSynthetic(item);
  // The pusher stores the document's KIE answer (and schema) on page 1 only; field locations (kie_boxes) ride
  // on every page.
  const pageSynthetics = useMemo(() => pages.map(pageSynthetic), [pages]);
  const answerPage = useMemo(() => pageSynthetics.find((entry) => entry !== null && entry.fields !== undefined &&
     typeof entry.fields === "object" && entry.fields !== null) ?? null, [pageSynthetics]);
  const syntheticKie = synthetic !== null && answerPage !== null;
  const kieFields = useMemo(() => (syntheticKie ? answerPage.fields : labelKie.length > 0 ?
    fieldsFromLabels(labelKie) : undefined),
  [syntheticKie, answerPage, labelKie]);
  const kieSchema = syntheticKie ? answerPage.schema : undefined;
  const kie = kieFields !== undefined;
  const kieElsewhere = synthetic !== null && !kie && synthetic.truth !== "parsing" && synthetic.page > 1;
  const kieCount = (kie ? kieLeafCount(kieFields) : 0) + shared.reduce((total, answer) => total +
    kieLeafCount(answer.fields), 0);
  const pageLabel = parsing.length > 0 && parsing.every((object) => object.task === "object-detection") ?
    "Detection" : translate("Nhãn trang");
  // Shared document answers and page fields use the same panel so neither hides page labels below it.
  const hasKie = kie || shared.length > 0;
  const both = hasKie && parsing.length > 0;
  const activePanel = panel ?? "blocks";
  const showKie = hasKie && (!both || activePanel === "kie");
  const boxes = useMemo(() => kieBoxes(synthetic?.kie_boxes), [synthetic?.kie_boxes]);
  const kieObjects = useMemo(() => (syntheticKie && boxes ? kieBoxObjects(
    boxes, kieFields, item.width, item.height, kieSchema,
  ) :
    kieLabelObjects(labelKie, kieFields)),
  [syntheticKie, boxes, kieSchema, labelKie, kieFields, item.width, item.height]);
  // Fields whose boxes sit on another page of the document: pointer -> page index (first page that has it).
  const elsewhere = useMemo(() => {
    const map = new Map<string, number>();
    pageSynthetics.forEach((entry, index) => {
      if (index === pageIndex) return;
      for (const pointer of Object.keys(kieBoxes(entry?.kie_boxes) ?? {})) {
        if (!(boxes && pointer in boxes) &&
         !map.has(pointer)) map.set(pointer, index);
      }
    });
    return map;
  }, [pageSynthetics, pageIndex, boxes]);
  function jump(pointer: string): void {
    const index = elsewhere.get(pointer);
    if (index === undefined) return;
    pending.current = kieBoxKey(pointer, 0);
    setPanel("kie");
    setPageItem(pages[index]);
  }
  // The canvas draws the panel's own boxes: parsing blocks, or the KIE field locations (none when the page
  // has no locations).
  const canvasObjects = showKie ? kieObjects : parsing;
  const [selection, select] = useObjectSelection(canvasObjects, selected, setSelected);
  // Raw keeps the complete stored label; rendered mode shows its text or HTML.
  const regions = useMemo(() => parsing.map((object) => {
    const region = labelRegion(object, item.width, item.height);
    return side === "raw" ? { ...region, text: JSON.stringify(object.data, null, 2) } : region;
  }), [parsing, item.width, item.height, side]);
  const previousObjects = useRef<LabelObject[]>([]);
  const error = actionError ?? workspaceQuery.error?.message;
  const loading = workspaceQuery.isFetching;
  useEffect(() => { if (pending.current === null) setSelected(null); setError(null); }, [datasetId,
    item.content_sha256, version]);
  useEffect(() => {
    const previous = previousObjects.current;
    if (pending.current !== null) {
      const key = pending.current;
      if (canvasObjects.some((object) => object.key === key)) { pending.current = null; setSelected(key); }
      previousObjects.current = canvasObjects;
      return;
    }
    setSelected((key) => {
      if (canvasObjects.some((object) => object.key === key)) return key;
      const identity = previous.find((object) => object.key === key)?.identity;
      return identity ? canvasObjects.find((object) => object.identity === identity)?.key ?? null : null;
    });
    previousObjects.current = canvasObjects;
  }, [canvasObjects]);
  function refreshImage(): void {
    setError(null);
    setRefresh((value) => value + 1);
    void client.invalidateQueries({ queryKey: scope });
  }

  async function reviewImported(id: string, decision: "accepted" | "rejected"): Promise<void> {
    setReviewing(true); setError(null);
    try { await reviewAnnotationSet(id, decision); refreshImage(); onUpdated(); } catch (reason) {
      setError(String(reason));
    } finally { setReviewing(false); }
  }

  const selectedTitle = tab === "history" ? "Lịch sử nhãn" : version ?? "Bản đang làm";
  return <Modal open getContainer={false} footer={null} onCancel={onClose} width="94vw" style={{ top: 24 }}
    className="hub-image-inspector" title={<div className="hub-inspector-title"><strong>{item.original_name}</strong>
      <Tag>{selectedTitle}</Tag></div>}>
    <div className="hub-inspector-toolbar">
      <div><Button icon={<LeftOutlined />} aria-label={translate("Ảnh trước")} data-testid="image-previous" disabled={
        onPrevious === null} onClick={() => onPrevious?.()} />
      <Button icon={<RightOutlined />} aria-label={translate("Ảnh sau")} data-testid="image-next" disabled={onNext === null}
        onClick={() => onNext?.()} />
      <span>{item.width} × {item.height}</span>
      {tab === "labels" && <label className="hub-image-version">{translate("Phiên bản")}<select aria-label={translate("Phiên bản nhãn")} data-testid="image-view-version" value={version ?? ""}
        onChange={(event) => {
          setSelected(null);
          setVersion(event.target.value || null);
        }}>
        <option value="">{translate("Bản đang làm")}</option>
        {versions.map((entry) => <option key={entry.dataset_version} value={entry.dataset_version}>{
          entry.dataset_version}</option>)}
      </select>
      </label>}</div>
      <div>
        {tab === "labels" && data?.can_edit && <Button danger icon={<DeleteOutlined />} data-testid="image-remove"
          onClick={() => setRemoving(true)}>{translate("Xóa ảnh")}</Button>}
        <Button icon={<ReloadOutlined />} data-testid="image-refresh" onClick={refreshImage} loading={
          tab === "labels" && loading}>{translate("Làm mới")}</Button>
        {tab === "labels" && data?.can_edit && data.edit_targets.map((target) => <Button key={target.job_id} type=
          "primary" icon={<EditOutlined />}
        data-testid={`image-edit-${target.job_id}`} href={target.url} target="_blank" rel="noopener noreferrer">{translate("Chỉnh sửa")}{data.edit_targets.length > 1 ? ` · ${target.task}` : ""}</Button>)}
        {tab === "labels" && data?.can_edit && data.edit_targets.length === 0 && <Button data-testid="image-assign"
          onClick={onAssignment}>{translate("Phân công để gán nhãn")}</Button>}
      </div>
    </div>
    {tab === "labels" && error && <Alert type="error" showIcon data-testid="image-label-error" message=
      {translate("Không tải được chi tiết nhãn")} description={error} />}
    {tab === "labels" && version && <div className=
      "hub-inspector-readonly">{translate("Phiên bản đã chốt · Chỉ xem · Nhãn giữ nguyên tại thời điểm tạo phiên bản")}</div>}
    <Tabs className="hub-inspector-tabs" activeKey={tab} onChange={setTab} items={[
      { key: "labels", label: <span data-testid="image-tab-labels">{translate("Nhãn (")}{objects.length + shared.length})</span> },
      { key: "history", label: <span data-testid="image-tab-history">{translate("Lịch sử nhãn")}</span> },
    ]} />
    {removing && <UpdateDatasetDialog datasetId={datasetId} removeHashes={[item.content_sha256]}
      onClose={() => setRemoving(false)} onUpdated={() => { onClose(); onUpdated(); }} />}
    {tab === "history" ? <ImageLabelHistory key={refresh} datasetId={datasetId} item={item} /> :
      <div className={`hub-inspector-workspace${pages.length > 1 ? " with-thumbs" : ""}`} style={{
        "--infer-side":
         `${width}px`,
      } as CSSProperties}>
        {pages.length > 1 && <ol className="infer-thumbs hub-inspector-thumbs" data-testid="image-pages" aria-label=
          {translate("Các trang của tài liệu")}>
          {pages.map((entry, index) => {
            const count = Object.keys(kieBoxes(pageSynthetics[index]?.kie_boxes) ?? {}).length;
            return <li key={entry.content_sha256}><button type="button" className={
              `infer-thumb${index === pageIndex ? " active" : ""}`}
            aria-current={index === pageIndex ? "page" : undefined} data-testid={`image-page-${index + 1}`} title=
              {entry.original_name}
            onClick={() => { setSelected(null); setPageItem(entry); }}>
              <img src={entry.url} alt="" loading="lazy" />
              <span className="infer-thumb-label"><span>{index + 1}</span>{count > 0 && <small>{
                count}{` ${translate("trường")}`}</small>}</span>
            </button></li>;
          })}
        </ol>}
        <ImageCanvas item={item} objects={canvasObjects} selected={selected} onSelect={setSelected} />
        <div className="infer-resizer" role="separator" aria-orientation="vertical" aria-label={translate("Kéo để đổi độ rộng")}
          onPointerDown={startResize} />
        <aside className="infer-side" aria-label={translate("Nhãn của ảnh")}>
          <div className="infer-inspector-head"><div className="infer-inspector-title">
            {both ? <Segmented size="small" value={activePanel} data-testid="image-panel" aria-label={translate("Nội dung bên phải")}
              options={[{
                value: "blocks",
                label: <span className="hub-panel parsing" data-testid="image-panel-blocks">{pageLabel} · {
                  parsing.length}</span>,
              },
              { value: "kie", label: <span className="hub-panel kie" data-testid="image-panel-kie">KIE · {kieCount}</span> }]}
              onChange={(value) => { setSelected(null); setPanel(value as "blocks" | "kie"); }} /> :
              <small>{shared.length > 0 ? <><span className="hub-panel kie">KIE</span>{` ${translate("· Đáp án tài liệu")}`}</> :
                kie ? <><span className="hub-panel kie">KIE</span> · {kieCount}{` ${translate("trường")}`}</> : <><span className=
                  "hub-panel parsing">{pageLabel}</span> · {parsing.length}{` ${translate("nhãn")}`}</>}
              {kieElsewhere ? ` ${translate("· KIE ở trang 1")}` : ""}</small>}
            <Segmented className="cvat-annotation-view-switch" size="small" value={side} data-testid=
              "image-side-view" aria-label={translate("Cách hiển thị nhãn")}
            options={[{ value: "rendered", label: <span data-testid="image-side-rendered">{translate("Hiển thị")}</span> }, { value: "raw", label: <span data-testid="image-side-raw">{translate("Raw")}</span> }]} onChange={(value) => setSide(
              value as "rendered" | "raw")} />
          </div></div>
          {workspaceQuery.isPending ? <Spin /> : <>
            {showKie && <DocumentKie answers={shared} />}
            {parsing.length === 0 && !kie && shared.length === 0 && <p className="infer-blocks-empty">{data && data.labels.length > 0 ?
              translate("Bản nhãn đã được lưu. Xem dữ liệu nhãn đã lưu bên dưới.") : kieElsewhere ?
                translate("Trường KIE của mẫu này nằm ở trang 1.") : translate("Chưa có nhãn được lưu")}</p>}
            {parsing.length > 0 && !showKie && <InferBlocks regions={regions} selection={selection} onSelect={
              select("list")} raw={side === "raw"} />}
            {showKie && <KieFields fields={kieFields} schema={kieSchema} raw={side === "raw"}
              objects={kieObjects} selection={selection} onSelect={select("list")} elsewhere={elsewhere} onJump={
                jump} />}
            <div className="hub-inspector-extra">
              {data && data.labels.length > 0 && <details className=
                "hub-label-source"><summary>{translate("Dữ liệu nhãn đã lưu")}</summary>
                {data.labels.map((label) => <div key={label.annotation_set_id}><strong>{label.task} · {
                  label.annotation_format}</strong>
                <p>{label.review_status === "accepted" ? "Đã duyệt" : "Chưa duyệt"}</p>
                {data.can_edit && label.source_system !== "cvat" && <div>
                  <p>{translate("Thao tác duyệt áp dụng cho toàn bộ bộ nhãn nhập này.")}</p>
                  <Button size="small" loading={reviewing} disabled={label.review_status === "accepted"} onClick={
                    () => { void reviewImported(label.annotation_set_id, "accepted"); }}>{translate("Duyệt bộ nhãn")}</Button>
                  <Button size="small" loading={reviewing} onClick={() => {
                    void reviewImported(label.annotation_set_id, "rejected");
                  }}>{translate("Từ chối bộ nhãn")}</Button>
                </div>}
                <pre>{JSON.stringify(label.label, null, 2)}</pre></div>)}</details>}
              {synthetic && <SyntheticSection synthetic={synthetic} />}
            </div>
          </>}
        </aside>
      </div>}
  </Modal>;
}
