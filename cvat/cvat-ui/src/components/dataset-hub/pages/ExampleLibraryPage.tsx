import { formatMessage, translate } from "i18n";
import {
  Fragment, useMemo, useRef, useState, type CSSProperties, type ReactNode,
} from "react";
import { useParams } from "react-router-dom";
import {
  Alert, Button, Empty, Input, Modal, Select, Skeleton, Tag,
} from "antd";
import { ExpandOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import HubQueryProvider from "../api/HubQueryProvider";
import {
  exampleImageUrl, getExampleLibrary, getExamplePage, searchDatasets, setExampleDataset,
  type ExampleBox, type ExamplePage,
} from "../api/client";
import "../styles/theme.css";
import "../index.css";
import "./example-library.css";

const COLORS = ["#e60028", "#2563eb", "#16a34a", "#d97706", "#7c3aed", "#0891b2", "#db2777", "#65a30d", "#ea580c", "#475569"];
const ALL = "";

type Crop = { page: ExamplePage; index: number; box: ExampleBox };

/**
 * Library of reference pages for one dataset: annotators pick a label and see how that label was drawn on
 * real pages, then open a page to read every box with its transcription. The pages come from another Hub
 * dataset that a Hub administrator chooses as this dataset's example library.
 */
export default function ExampleLibraryPage(): JSX.Element {
  return <div className="dataset-hub-page example-library-scroll"><HubQueryProvider><Library /></HubQueryProvider></div>;
}

function Library(): JSX.Element {
  const { datasetId } = useParams<{ datasetId: string }>();
  const initial = new URLSearchParams(window.location.search).get("label") ?? ALL;
  const [picked, setLabel] = useState(initial);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<{ page: string; box: number | null } | null>(null);
  const client = useQueryClient();
  const library = useQuery({
    queryKey: ["examples", datasetId], queryFn: ({ signal }) => getExampleLibrary(datasetId, signal),
  });
  const { data } = library;
  const colors = useMemo(() => new Map((data?.labels ?? [])
    .map((entry, index) => [entry.name, COLORS[index % COLORS.length]])), [data?.labels]);
  const datasets = useQuery({
    queryKey: ["example-dataset-choices"],
    enabled: !!data?.can_edit,
    queryFn: ({ signal }) => searchDatasets({ limit: 500, offset: 0 }, signal),
  });
  const choose = useMutation({
    mutationFn: (example: string | null) => setExampleDataset(datasetId, example),
    onSuccess: (result) => { client.setQueryData(["examples", datasetId], result); setLabel(ALL); },
  });

  // A label from the annotation page may differ in case or have no examples yet; show every page then.
  const label = !data || picked === ALL ? picked :
    data.labels.find((entry) => entry.name.toLowerCase() === picked.toLowerCase())?.name ?? ALL;
  const needle = query.trim().toLowerCase();
  const crops: Crop[] = useMemo(() => (data?.pages ?? []).flatMap((page) => page.boxes
    .map((box, index) => ({ page, index, box }))
    .filter((crop) => crop.box.label === label)), [data?.pages, label]);
  const pages = (data?.pages ?? []).filter((page) => !needle || page.stem.toLowerCase().includes(needle));
  const total = data?.pages.reduce((sum, page) => sum + page.boxes.length, 0) ?? 0;

  return <main className="example-library" data-testid="example-library">
    <header className="example-library-header">
      <div>
        <p className="example-library-eyebrow">{translate("Thư viện mẫu")}</p>
        <h1>{data?.dataset_name || translate("Dataset")}</h1>
        {data?.example && <p className="example-library-sub">
          {formatMessage("Mẫu lấy từ dataset \"{0}\" · {1} trang · {2} vùng nhãn",
            [data.example.name, String(data.pages.length), String(total)])}</p>}
      </div>
      {data?.can_edit && <label className="example-library-admin">
        <span>{translate("Dataset mẫu")}</span>
        <Select showSearch allowClear optionFilterProp="label" placeholder={translate("Chọn dataset làm thư viện mẫu")}
          data-testid="example-dataset-select" loading={datasets.isLoading || choose.isPending}
          value={data.example?.id} onChange={(value?: string) => choose.mutate(value ?? null)}
          options={(datasets.data?.items ?? []).filter((item) => item.dataset_id !== datasetId).map((item) => ({
            value: item.dataset_id, label: item.pretty_name || item.slug,
          }))} />
      </label>}
    </header>
    {[library.error, choose.error, datasets.error].filter(Boolean).map((error) => <Alert key={String(error)} type="error" showIcon
      message={String(error)} />)}
    {library.isLoading && <Skeleton active paragraph={{ rows: 8 }} />}
    {data && data.pages.length === 0 && <Empty description={!data.example ? (data.can_edit ?
      translate("Chưa có thư viện mẫu. Chọn một dataset đã gán nhãn ở ô \"Dataset mẫu\" phía trên.") :
      translate("Dataset này chưa có thư viện mẫu.")) : translate("Dataset mẫu chưa có ảnh nào.")} />}
    {data && data.pages.length > 0 && <div className="example-library-body">
      <nav className="example-labels" aria-label={translate("Nhãn")}>
        <button type="button" className={label === ALL ? "active" : ""} aria-pressed={label === ALL}
          data-testid="example-label-all" onClick={() => setLabel(ALL)}>
          <span>{translate("Tất cả trang")}</span><b>{data.pages.length}</b>
        </button>
        {data.labels.map((entry) => <button type="button" key={entry.name} className={label === entry.name ? "active" : ""}
          aria-pressed={label === entry.name} data-testid={`example-label-${entry.name}`} onClick={() => setLabel(entry.name)}>
          <i style={{ background: colors.get(entry.name) }} aria-hidden />
          <span>{entry.name}{!entry.in_dataset && <Tag className="example-outside">{translate("ngoài bộ nhãn")}</Tag>}</span>
          <b>{entry.count}</b>
        </button>)}
      </nav>
      <section className="example-content">
        {label === ALL ? <>
          <Input.Search allowClear placeholder={translate("Tìm theo tên trang")} value={query} className="example-search"
            onChange={(event) => setQuery(event.target.value)} />
          <div className="example-pages">
            {pages.map((page) => <button type="button" key={page.id} className="example-page-card"
              data-testid={`example-page-${page.id}`} onClick={() => setOpen({ page: page.id, box: null })}>
              <span className="example-page-thumb" style={{ aspectRatio: `${page.width} / ${page.height}` }}>
                <img src={exampleImageUrl(datasetId, page.id)} alt="" loading="lazy" />
                <PageBoxes page={page} colors={colors} selected={null} />
              </span>
              <span className="example-page-name" title={page.stem}>{page.stem}</span>
              <small>{formatMessage("{0} vùng", [String(page.boxes.length)])}</small>
            </button>)}
          </div>
        </> : <>
          <h2 className="example-crop-title">
            <i style={{ background: colors.get(label) }} aria-hidden />{label}
            <small>{formatMessage("{0} mẫu trên {1} trang", [String(crops.length),
              String(new Set(crops.map((crop) => crop.page.id)).size)])}</small>
          </h2>
          <div className="example-crops">
            {crops.map((crop) => <button type="button" key={`${crop.page.id}-${crop.index}`} className="example-crop"
              data-testid="example-crop" title={crop.page.stem}
              onClick={() => setOpen({ page: crop.page.id, box: crop.index })}>
              <CropView datasetId={datasetId} crop={crop} color={colors.get(label) ?? COLORS[0]} />
              <span className="example-crop-name">{crop.page.stem}</span>
            </button>)}
          </div>
        </>}
      </section>
    </div>}
    {open && <PageViewer datasetId={datasetId} pageId={open.page} initialBox={open.box} colors={colors}
      onClose={() => setOpen(null)} />}
  </main>;
}

/** A tile that shows the box with some page around it, keeping the tile between portrait and wide banner. */
function CropView({ datasetId, crop, color }: { datasetId: string; crop: Crop; color: string }): JSX.Element {
  const { page, box } = crop;
  const [x, y, w, h] = box.box;
  const pad = Math.max(w, h) * 0.06 + 6;
  let cw = w + pad * 2;
  let ch = h + pad * 2;
  // Very tall or very wide regions get more context instead of a distorted tile.
  if (ch / cw > 1.4) cw = ch / 1.4;
  if (cw / ch > 5) ch = cw / 5;
  cw = Math.min(cw, page.width);
  ch = Math.min(ch, page.height);
  const cx = Math.min(Math.max(x + w / 2 - cw / 2, 0), page.width - cw);
  const cy = Math.min(Math.max(y + h / 2 - ch / 2, 0), page.height - ch);
  const percent = (value: number, of: number): string => `${(value / of) * 100}%`;
  const image: CSSProperties = {
    width: percent(page.width, cw), height: percent(page.height, ch), left: percent(-cx, cw), top: percent(-cy, ch),
  };
  const outline: CSSProperties = {
    left: percent(x - cx, cw),
    top: percent(y - cy, ch),
    width: percent(w, cw),
    height: percent(h, ch),
    borderColor: color,
  };
  return <span className="example-crop-frame" style={{ aspectRatio: `${cw} / ${ch}` }}>
    <img src={exampleImageUrl(datasetId, page.id)} alt="" loading="lazy" style={image} />
    <span className="example-crop-outline" style={outline} aria-hidden />
  </span>;
}

function PageBoxes({
  page, colors, selected, onSelect,
}: {
  page: ExamplePage; colors: Map<string, string>; selected: number | null; onSelect?: (index: number) => void;
}): JSX.Element {
  return <svg className="example-overlay" viewBox={`0 0 ${page.width} ${page.height}`} preserveAspectRatio="none" aria-hidden>
    {page.boxes.map((box, index) => {
      const [x, y, w, h] = box.box;
      const color = colors.get(box.label) ?? COLORS[0];
      const active = selected === index;
      return <rect key={index} x={x} y={y} width={w} height={h} stroke={color} fill={color}
        fillOpacity={active ? 0.16 : 0.04} strokeOpacity={selected === null || active ? 1 : 0.45}
        strokeWidth={active ? 4 : 2} vectorEffect="non-scaling-stroke"
        onClick={onSelect ? () => onSelect(index) : undefined} className={onSelect ? "clickable" : undefined} />;
    })}
  </svg>;
}

function PageViewer({
  datasetId, pageId, initialBox, colors, onClose,
}: {
  datasetId: string; pageId: string; initialBox: number | null; colors: Map<string, string>; onClose: () => void;
}): JSX.Element {
  const [selected, setSelected] = useState<number | null>(initialBox);
  const [original, setOriginal] = useState(false);
  const detail = useQuery({
    queryKey: ["example", datasetId, pageId], queryFn: ({ signal }) => getExamplePage(datasetId, pageId, signal),
  });
  const page = detail.data;
  const list = useRef<HTMLOListElement>(null);
  function select(index: number): void {
    setSelected(index);
    list.current?.querySelector(`[data-box="${index}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
  return <Modal open onCancel={onClose} footer={null} width="min(1500px, 96vw)" rootClassName="dataset-hub-page"
    className="example-viewer-modal" title={page?.stem ?? translate("Trang mẫu")} destroyOnClose>
    {detail.error && <Alert type="error" showIcon message={String(detail.error)} />}
    {!page ? <Skeleton active paragraph={{ rows: 10 }} /> : <div className="example-viewer" data-testid="example-viewer">
      <div className="example-viewer-image">
        <div className="example-viewer-canvas" style={{ aspectRatio: `${page.width} / ${page.height}` }}>
          <img src={exampleImageUrl(datasetId, page.id, original)} alt={page.stem} />
          <PageBoxes page={page} colors={colors} selected={selected} onSelect={select} />
        </div>
      </div>
      <aside className="example-viewer-side">
        <div className="example-viewer-tools">
          <Button size="small" icon={<ExpandOutlined />} onClick={() => setOriginal((value) => !value)}>
            {original ? translate("Ảnh xem nhanh") : translate("Ảnh gốc độ nét cao")}</Button>
        </div>
        <ol ref={list} className="example-box-list">
          {page.boxes.map((box, index) => <li key={index} data-box={index} className={selected === index ? "active" : ""}>
            <button type="button" onClick={() => setSelected(index)} aria-pressed={selected === index}>
              <i style={{ background: colors.get(box.label) }} aria-hidden />
              <strong>{box.label}</strong>
              <small>#{index + 1}</small>
            </button>
            {box.content ? <div className="example-box-content"><SafeHtml html={box.content} /></div> :
              <p className="example-box-empty">{translate("Không có nội dung")}</p>}
          </li>)}
        </ol>
      </aside>
    </div>}
  </Modal>;
}

const ALLOWED = new Set(["p", "b", "strong", "i", "em", "u", "br", "sub", "sup", "span", "div", "ul", "ol", "li",
  "table", "thead", "tbody", "tfoot", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6"]);

/** Renders transcription HTML through a tag whitelist: no attributes except table spans, no raw markup. */
function SafeHtml({ html }: { html: string }): JSX.Element {
  const nodes = useMemo(
    () => Array.from(new DOMParser().parseFromString(html, "text/html").body.childNodes), [html],
  );
  return <>{nodes.map((node, index) => <Fragment key={index}>{render(node)}</Fragment>)}</>;
}

function render(node: Node): ReactNode {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent;
  if (node.nodeType !== Node.ELEMENT_NODE) return null;
  const element = node as Element;
  const children = Array.from(element.childNodes)
    .map((child, index) => <Fragment key={index}>{render(child)}</Fragment>);
  const tag = element.tagName.toLowerCase();
  if (!ALLOWED.has(tag)) return <>{children}</>;
  if (tag === "br") return <br />;
  const span = (name: string): number | undefined => {
    const value = Number(element.getAttribute(name));
    return Number.isInteger(value) && value > 1 && value <= 100 ? value : undefined;
  };
  const cell = tag === "td" || tag === "th";
  const props = cell ? { colSpan: span("colspan"), rowSpan: span("rowspan") } : {};
  const Name = tag as keyof JSX.IntrinsicElements;
  return <Name {...props}>{children}</Name>;
}
