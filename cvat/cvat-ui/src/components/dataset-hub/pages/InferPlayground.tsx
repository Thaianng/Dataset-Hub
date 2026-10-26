import { useEffect, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import { Alert, Button, InputNumber, Progress, Segmented, Spin, Tag, Tooltip } from "antd";
import { CheckCircleOutlined, ExperimentOutlined, LeftOutlined, PauseOutlined, PicLeftOutlined, PlayCircleOutlined, RedoOutlined,
  RightOutlined, CloseOutlined, CloudUploadOutlined, SettingOutlined } from "@ant-design/icons";
import AnnotationContent, { hasAnnotationHtml } from "components/common/annotation-content";
import { getPlaygroundPage, keepPlaygroundPdf } from "../api/client";
import type { InferResult, InferTask, PlaygroundPdf } from "../api/client";
import InferBlocks from "./InferBlocks";
import InferCanvas, { NO_SELECTION, useSideWidth } from "./InferCanvas";
import KieFields from "./workspace/KieFields";
import { kieLeafCount } from "./workspace/kie";
import "./workspace/data-workspace.css";
import type { Selection } from "./InferCanvas";

type Source = { kind: "image"; name: string; url: string } | { kind: "pdf"; name: string; pdf: PlaygroundPdf };
type PageState = { status: "idle" | "queued" | "running" | "done" | "error"; result?: InferResult; error?: string };

// Like the IDP webapp: two pages in flight, the page on screen goes first.
const WORKERS = 2;
const THUMB_WIDTH = 160;
// Full pages kept in memory (about 1-2 MB each); thumbnails are small and all kept.
const CACHED_PAGES = 48;
const IDLE: PageState = { status: "idle" };

function dataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => typeof reader.result === "string" ? resolve(reader.result) : reject(new Error("Không đọc được ảnh."));
    reader.onerror = () => reject(new Error("Không đọc được ảnh."));
    reader.readAsDataURL(blob);
  });
}

const MAX_UPLOAD = 50 * 1024 * 1024;
const MAX_INFER_IMAGE = 10 * 1024 * 1024; // the server's cap on an inline image
const SHRUNK_SIDE = 3000;

/** Images over the server cap are redrawn at most 3000 px on the long side as JPEG, which lands well under it. */
async function imageForInfer(file: File): Promise<string> {
  if (file.size <= MAX_INFER_IMAGE) return dataUrl(file);
  const bitmap = await createImageBitmap(file).catch(() => { throw new Error("Không đọc được ảnh."); });
  const scale = Math.min(1, SHRUNK_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return canvas.toDataURL("image/jpeg", 0.9);
}

function message(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}

function remembered(key: string, fallback: string): string {
  try { return localStorage.getItem(key) ?? fallback; } catch { return fallback; }
}

function remember(key: string, value: string): void {
  try { localStorage.setItem(key, value); } catch { /* Chỉ mất phần ghi nhớ. */ }
}

type CachedPage = { blob: Blob; url: string };

/**
 * Page images of one PDF, fetched once and shared by the queue and the viewer: a page the model has seen, or a
 * neighbour fetched ahead, opens at once. Least recently used full pages are dropped past CACHED_PAGES.
 */
class PageCache {
  private entries = new Map<string, Promise<CachedPage>>();
  private ready = new Map<string, string>();

  constructor(private readonly pdfId: string, private readonly dpi: number) {}

  get(page: number, width = 0): Promise<CachedPage> {
    const key = `${page}:${width}`;
    const known = this.entries.get(key);
    if (known) { this.entries.delete(key); this.entries.set(key, known); return known; }
    const entry = getPlaygroundPage(this.pdfId, page, width || undefined, this.dpi).then((blob) => {
      const url = URL.createObjectURL(blob);
      // Dropped while loading: nobody will show it.
      if (!this.entries.has(key)) URL.revokeObjectURL(url);
      else this.ready.set(key, url);
      return { blob, url };
    });
    entry.catch(() => { this.entries.delete(key); });
    this.entries.set(key, entry);
    const full = [...this.entries.keys()].filter((item) => item.endsWith(":0"));
    full.slice(0, Math.max(0, full.length - CACHED_PAGES)).forEach((item) => this.drop(item));
    return entry;
  }

  /** The object URL of a page already loaded, without waiting. */
  peek(page: number, width = 0): string | undefined {
    const key = `${page}:${width}`;
    const url = this.ready.get(key);
    const entry = this.entries.get(key);
    // Looking at a page counts as using it, so the page on screen is never the one dropped.
    if (url && entry) { this.entries.delete(key); this.entries.set(key, entry); }
    return url;
  }

  /** Frees every page; a page asked for later is fetched again. */
  close(): void {
    [...this.entries.keys()].forEach((key) => this.drop(key));
  }

  private drop(key: string): void {
    const url = this.ready.get(key);
    if (url) URL.revokeObjectURL(url);
    this.ready.delete(key);
    this.entries.delete(key);
  }
}

/** A page from the cache as an object URL plus a load error; an empty URL while it loads. */
function usePage(cache: PageCache | null, page: number, width = 0, visible = true): [string, string] {
  const key = `${page}:${width}`;
  const [loaded, setLoaded] = useState<{ key: string; url: string; error: string } | null>(null);
  const peeked = cache?.peek(page, width);
  useEffect(() => {
    if (!cache || !visible || peeked) return undefined;
    let live = true;
    cache.get(page, width).then(
      (entry) => { if (live) setLoaded({ key, url: entry.url, error: "" }); },
      (reason) => { if (live) setLoaded({ key, url: "", error: message(reason) }); });
    return () => { live = false; };
  }, [cache, key, visible, peeked]);
  if (peeked) return [peeked, ""];
  return loaded?.key === key ? [loaded.url, loaded.error] : ["", ""];
}

function Thumb({ cache, page, state, active, onOpen }: { cache: PageCache; page: number; state: PageState; active: boolean; onOpen: () => void }) {
  const button = useRef<HTMLButtonElement>(null);
  const [visible, setVisible] = useState(false);
  const [url] = usePage(cache, page, THUMB_WIDTH, visible);
  useEffect(() => {
    const element = button.current;
    if (!element) return undefined;
    const observer = new IntersectionObserver(([entry]) => { if (entry.isIntersecting) { setVisible(true); observer.disconnect(); } }, { rootMargin: "300px" });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    // Scroll only the thumbnail rail, never the page around it.
    const element = button.current;
    const rail = element?.closest<HTMLElement>(".infer-thumbs");
    if (!active || !element || !rail) return;
    const top = element.offsetTop;
    if (top < rail.scrollTop || top + element.offsetHeight > rail.scrollTop + rail.clientHeight) {
      rail.scrollTo({ top: top - (rail.clientHeight - element.offsetHeight) / 2, behavior: "smooth" });
    }
  }, [active]);
  const blocks = state.result?.regions.length;
  return <li><button ref={button} type="button" className={`infer-thumb ${state.status}${active ? " active" : ""}`} aria-current={active ? "page" : undefined}
    data-testid={`infer-thumb-${page}`} onClick={onOpen} title={`Trang ${page}`}>
    {url ? <img src={url} alt="" /> : <span className="infer-thumb-blank" />}
    <span className="infer-thumb-label"><span>{page}</span>
      {state.status === "running" ? <Spin size="small" /> : state.status === "done" ? <small>{blocks} khối</small>
        : state.status === "error" ? <small className="error">Lỗi</small> : state.status === "queued" ? <small>Chờ</small> : null}</span>
  </button></li>;
}

type Doc = { id: number; source: Source | null; pages: PageState[] };

function countOf(pages: PageState[]): Record<PageState["status"], number> {
  const counts = { done: 0, error: 0, running: 0, queued: 0, idle: 0 };
  pages.forEach((item) => { counts[item.status] += 1; });
  return counts;
}

/**
 * The playground: images and PDFs added this session, listed on the left, each run page by page and shown as
 * image + blocks. Nothing is saved; a PDF stays on the server for a few hours so pages can be read without
 * uploading it again, and the list itself is gone on reload.
 */
export default function InferPlayground({ fields, parameters, summary, task, ready, notReadyHint, run, onBusyChange }: {
  fields: ReactNode; parameters: ReactNode; summary: string; task: InferTask; ready: boolean; notReadyHint: string;
  /** images: every page of the document, for a task that answers once per document (KIE). */
  run: (image: string | null, images?: string[]) => Promise<InferResult>; onBusyChange: (busy: boolean) => void;
}) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [current, setCurrent] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [selection, setSelection] = useState<Selection>(NO_SELECTION);
  const [side, setSide] = useState<"rendered" | "raw">(() => remembered("dh-infer-playground-side", "rendered") === "raw" ? "raw" : "rendered");
  const [thumbs, setThumbs] = useState(() => remembered("dh-infer-playground-thumbs", "1") === "1");
  const [dpi, setDpi] = useState(() => Number(remembered("dh-infer-pdf-dpi", "200")) || 200);
  const [settings, setSettings] = useState(() => remembered("dh-infer-playground-settings", "0") === "1");
  const [width, startResize] = useSideWidth("dh-infer-result-width", 440);
  const inFlight = useRef(new Set<string>());
  const nextId = useRef(1);
  // ponytail: one cache per PDF and dpi, freed when the document leaves the list or the page unmounts; an old dpi's
  // pages linger until then.
  const caches = useRef(new Map<string, PageCache>());
  const dpiRef = useRef(dpi);
  dpiRef.current = dpi;
  const latestRun = useRef(run);
  latestRun.current = run;

  function cacheFor(pdfId: string): PageCache {
    const key = `${pdfId}:${dpiRef.current}`;
    let cache = caches.current.get(key);
    if (!cache) { cache = new PageCache(pdfId, dpiRef.current); caches.current.set(key, cache); }
    return cache;
  }
  useEffect(() => () => { caches.current.forEach((cache) => cache.close()); }, []);

  const doc = docs.find((item) => item.id === activeId) ?? null;
  const source = doc?.source ?? null;
  const pages = doc?.pages ?? [IDLE];
  const pdf = source?.kind === "pdf" ? source.pdf : null;
  // A new dpi is a new set of page images; results already shown stay until the page is run again.
  const cache = pdf ? cacheFor(pdf.id) : null;
  const [pageUrl, pageError] = usePage(cache, current + 1);
  // Until the 200 dpi page arrives, the thumbnail stands in for it so a click shows the page at once.
  const imageUrl = source?.kind === "image" ? source.url : pageUrl || cache?.peek(current + 1, THUMB_WIDTH) || "";
  const page = pages[current] ?? IDLE;
  const counts = countOf(pages);
  const all = countOf(docs.flatMap((item) => item.pages));
  const busy = all.running + all.queued > 0;
  // text: prompt only; boxes: one request per page drawn on the canvas; kie: one request for the whole document, a field tree.
  const kind = task === "question-answering" ? "text" : task === "key-information-extraction" ? "kie" : "boxes";
  const boxes = kind === "boxes";
  const whole = kind === "kie";
  const canRun = ready && (kind === "text" || !!source);

  useEffect(() => { onBusyChange(busy); }, [busy]);
  useEffect(() => () => onBusyChange(false), []);
  useEffect(() => { setSelection(NO_SELECTION); }, [current, activeId]);
  useEffect(() => {
    // Fetch the neighbours ahead so ‹ › and ←/→ open them at once.
    [current, current + 2].filter((page) => page >= 1 && page <= pages.length).forEach((page) => { cache?.get(page).catch(() => undefined); });
  }, [cache, current]);

  function setPage(id: number, index: number, next: PageState): void {
    setDocs((items) => items.map((item) => item.id === id ? { ...item, pages: item.pages.map((state, position) => position === index || index < 0 ? next : state) } : item));
  }

  // The queue: whenever a slot is free, start the page on screen if it waits, then the open document's pages, then
  // the other documents in list order.
  useEffect(() => {
    const free = WORKERS - inFlight.current.size;
    if (free <= 0) return;
    const picks: { doc: Doc; index: number }[] = [];
    [...(doc ? [doc] : []), ...docs.filter((item) => item !== doc)].forEach((item) => {
      if (whole) {
        // One run per document: index -1 stands for all of its pages.
        if (picks.length < free && item.pages.some((state) => state.status === "queued") && !inFlight.current.has(`${item.id}:-1`)) picks.push({ doc: item, index: -1 });
        return;
      }
      const order = [...(item === doc ? [current] : []), ...item.pages.map((_, index) => index)];
      order.forEach((index) => {
        if (picks.length < free && item.pages[index]?.status === "queued" && !inFlight.current.has(`${item.id}:${index}`)
          && !picks.some((pick) => pick.doc === item && pick.index === index)) picks.push({ doc: item, index });
      });
    });
    if (!picks.length) return;
    picks.forEach((pick) => inFlight.current.add(`${pick.doc.id}:${pick.index}`));
    setDocs((items) => items.map((item) => {
      const mine = picks.filter((pick) => pick.doc.id === item.id);
      return mine.length ? { ...item, pages: item.pages.map((state, index) => mine.some((pick) => pick.index === index || pick.index < 0) ? { status: "running" } : state) } : item;
    }));
    picks.forEach((pick) => { void work(pick.doc, pick.index); });
  }, [docs, current]);

  async function work(item: Doc, index: number): Promise<void> {
    let next: PageState;
    try {
      const from = item.source;
      const pageImage = async (page: number): Promise<string> => from!.kind === "image" ? from!.url : dataUrl((await cacheFor(from!.pdf.id).get(page)).blob);
      if (index < 0) {
        // The whole document in one request, pages in order; the one answer is shown on every page.
        const images = from ? await Promise.all(item.pages.map((_, page) => pageImage(page + 1))) : [];
        next = { status: "done", result: await latestRun.current(images[0] ?? null, images) };
      } else {
        next = { status: "done", result: await latestRun.current(!from ? null : await pageImage(index + 1)) };
      }
    } catch (reason) { next = { status: "error", error: message(reason) }; }
    inFlight.current.delete(`${item.id}:${index}`);
    // A document removed meanwhile is simply not in the list any more.
    setPage(item.id, index, next);
  }

  function add(next: Source | null, n: number): void {
    const id = nextId.current++;
    // A new file runs at once when the model and prompt are ready, like the IDP webapp.
    const start: PageState = ready && (kind === "text" || !!next) ? { status: "queued" } : IDLE;
    setDocs((items) => [...items, { id, source: next, pages: Array.from({ length: n }, () => start) }]);
    setActiveId(id); setCurrent(0);
  }
  function open(id: number): void {
    if (id !== activeId) { setActiveId(id); setCurrent(0); }
  }
  function remove(id: number): void {
    const gone = docs.find((item) => item.id === id)?.source;
    const rest = docs.filter((item) => item.id !== id);
    if (gone?.kind === "pdf" && !rest.some((item) => item.source?.kind === "pdf" && item.source.pdf.id === gone.pdf.id)) {
      [...caches.current.keys()].filter((key) => key.startsWith(`${gone.pdf.id}:`)).forEach((key) => { caches.current.get(key)!.close(); caches.current.delete(key); });
    }
    setDocs(rest);
    if (id === activeId) { setActiveId(rest[rest.length - 1]?.id ?? null); setCurrent(0); }
  }
  async function fileSelected(file: File): Promise<void> {
    if (file.size > MAX_UPLOAD) { setError(`${file.name}: vượt quá 50 MB.`); return; }
    if (file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf")) {
      setLoading(true);
      try { const kept = await keepPlaygroundPdf(file); add({ kind: "pdf", name: file.name, pdf: kept }, kept.n_pages); }
      catch (reason) { setError(message(reason)); }
      finally { setLoading(false); }
      return;
    }
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) { setError("Chỉ nhận PDF, PNG, JPG, WEBP."); return; }
    try { add({ kind: "image", name: file.name, url: await imageForInfer(file) }, 1); }
    catch (reason) { setError(message(reason)); }
  }
  // Copied out of the input before its value is reset (that empties the live FileList), so the same file can be added again.
  async function filesSelected(files: File[]): Promise<void> {
    setError("");
    for (const file of files) await fileSelected(file);
  }
  function runAll(): void {
    if (!doc) { add(null, 1); return; }
    setDocs((items) => items.map((item) => item.id === doc.id ? { ...item, pages: item.pages.map((state) => state.status === "running" ? state : { status: "queued" }) } : item));
  }
  function runPage(index: number): void {
    if (!doc || pages[index]?.status === "running") return;
    // A document-level task runs all pages again, whichever page asked.
    setPage(doc.id, whole ? -1 : index, { status: "queued" });
  }
  function stop(): void {
    setDocs((items) => items.map((item) => ({ ...item, pages: item.pages.map((state) => state.status === "queued" ? IDLE : state) })));
  }
  function go(index: number): void {
    if (index >= 0 && index < pages.length) setCurrent(index);
  }
  useEffect(() => {
    if (pages.length < 2) return undefined;
    const keys = (event: KeyboardEvent): void => {
      const target = event.target as HTMLElement;
      if (event.altKey || event.ctrlKey || event.metaKey || target.closest("input, textarea, select, [contenteditable], .ant-select, .ant-modal, .ant-drawer")) return;
      if (event.key === "ArrowLeft") { event.preventDefault(); setCurrent((value) => Math.max(0, value - 1)); }
      if (event.key === "ArrowRight") { event.preventDefault(); setCurrent((value) => Math.min(pages.length - 1, value + 1)); }
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [pages.length]);

  const finished = counts.done + counts.error;
  const multi = pages.length > 1;
  const select = (from: Selection["from"]) => (index: number | null): void => setSelection((value) => ({ index, from, seq: value.seq + 1 }));
  const result = page.result;
  const regions = boxes ? result?.regions ?? [] : [];
  const pageLabel = multi ? `Trang ${current + 1}/${pages.length}` : source?.name ?? "";

  const notice = page.status === "running" ? <div className="infer-canvas-notice" role="status"><Spin size="small" /> {whole && multi ? "Đang chạy cả tài liệu…" : "Đang chạy trang này…"}</div>
    : page.status === "queued" ? <div className="infer-canvas-notice" role="status">Đang chờ trong hàng đợi · được ưu tiên vì đang xem</div>
    : page.status === "error" ? <div className="infer-canvas-notice failed" role="alert">{page.error}
      <Button size="small" onClick={() => runPage(current)}>Chạy lại</Button></div>
    : page.status === "idle" && finished ? <div className="infer-canvas-notice" role="status">Chưa chạy
      <Button size="small" disabled={!canRun} onClick={() => runPage(current)}>Chạy trang này</Button></div> : null;

  const sidePanel = <aside className="infer-side" data-testid="infer-side">
    <div className="infer-inspector-head">
      <div className="infer-inspector-title">
        <Segmented size="small" value={side} data-testid="infer-side-view" aria-label="Cách hiển thị kết quả"
          options={[{ value: "rendered", label: "Hiển thị" }, { value: "raw", label: "Raw" }]}
          onChange={(value) => { setSide(value as "rendered" | "raw"); remember("dh-infer-playground-side", String(value)); }} />
        {result && <small>{boxes ? `${result.regions.length} khối · ` : whole ? `${kieLeafCount(result.answer)} trường · ` : ""}{(result.elapsed_ms / 1000).toLocaleString("vi-VN", { maximumFractionDigits: 1 })} s</small>}
        {result && <Tooltip title="Chạy lại trang này với cấu hình hiện tại"><Button size="small" icon={<RedoOutlined />} aria-label="Chạy lại trang này"
          data-testid="infer-rerun-page" disabled={!canRun || page.status === "running" || page.status === "queued"} onClick={() => runPage(current)} /></Tooltip>}
      </div>
      {result?.truncated && <Alert type="warning" showIcon data-testid="infer-truncated" message="Model dừng ở giới hạn token; chỉ hiển thị các khối đã hoàn chỉnh." />}
    </div>
    {!result ? <p className="infer-blocks-empty">{page.status === "error" ? page.error : page.status === "running" || page.status === "queued" ? "Đang chờ kết quả…" : "Chưa có kết quả cho trang này."}</p>
      : boxes ? <InferBlocks regions={regions} selection={selection} onSelect={select("list")} raw={side === "raw"} />
      : whole ? <div className="infer-kie-result" data-testid="infer-kie-result">
        {result.schema_problems && result.schema_problems.length > 0 && <Alert type="warning" showIcon data-testid="infer-kie-problems"
          message="Đáp án lệch schema (giữ nguyên, không tự sửa)" description={<ul>{result.schema_problems.map((problem) => <li key={problem}>{problem}</li>)}</ul>} />}
        <KieFields fields={result.answer} schema={result.fields ? { fields: result.fields } : undefined} raw={side === "raw"} />
      </div>
      : side === "raw" ? <pre className="infer-raw-text" data-testid="infer-raw">{result.text}</pre>
      : <div className="infer-answer">{hasAnnotationHtml(result.text) ? <AnnotationContent content={result.text} /> : <p>{result.text}</p>}</div>}
  </aside>;

  const docStatus = (item: Doc): ReactNode => {
    const c = countOf(item.pages);
    const n = item.pages.length;
    const pagesLabel = item.source?.kind === "pdf" ? `${n} trang` : item.source ? "Ảnh" : "Chỉ prompt";
    return <small>{pagesLabel}{c.running || c.queued ? <> · <Spin size="small" /> {c.done}/{n}</> : c.error ? <span className="error"> · {c.error} lỗi</span>
      : c.done ? <span className="done"> · {n > 1 ? `${c.done}/${n} xong` : "Xong"}</span> : " · Chưa chạy"}</small>;
  };

  return <div className={`infer-columns infer-playground-columns${whole ? " with-kie" : ""}`}>
    <form className="training-card infer-form infer-input-card" data-testid="infer-input" onSubmit={(event) => { event.preventDefault(); runAll(); }}>
      <div className="infer-panel-heading"><span className="infer-panel-icon"><ExperimentOutlined aria-hidden="true" /></span>
        <div><h3>Đầu vào</h3><p>{settings ? "Chọn bài toán và ảnh hoặc PDF cần thử. Không lưu kết quả." : summary}</p></div>
        <Tooltip title={settings ? "Ẩn prompt, DPI và tham số" : "Hiện prompt, DPI và tham số"}>
          <Button size="small" type={settings ? "primary" : "default"} icon={<SettingOutlined />} data-testid="infer-settings-toggle" aria-pressed={settings}
            aria-label="Prompt, DPI và tham số" onClick={() => { setSettings(!settings); remember("dh-infer-playground-settings", settings ? "0" : "1"); }} />
        </Tooltip></div>
      {settings && fields}
      <div className="infer-image-field"><span>Ảnh hoặc PDF <span className="infer-field-optional">{kind !== "text" ? "Bắt buộc" : "Tuỳ chọn"}</span></span>
        <label className="infer-upload" htmlFor="infer-image"><CloudUploadOutlined aria-hidden="true" />
          <span><strong>{loading ? "Đang tải PDF lên…" : "Click để tải lên hoặc kéo thả"}</strong>
            <small>PDF, PNG, JPG, WEBP (tối đa 50 MB)</small></span>
          <input id="infer-image" data-testid="infer-image" type="file" multiple accept="image/png,image/jpeg,image/webp,application/pdf,.pdf"
            aria-required={kind !== "text" && !docs.length} disabled={loading} onChange={(event) => { const files = Array.from(event.target.files ?? []); event.target.value = ""; void filesSelected(files); }} />
        </label>
        {settings && <label className="infer-dpi" htmlFor="infer-dpi">DPI khi render PDF
          <InputNumber id="infer-dpi" data-testid="infer-dpi" size="small" min={72} max={600} step={50} value={dpi}
            onChange={(value) => { if (value) { setDpi(value); remember("dh-infer-pdf-dpi", String(value)); } }} />
          <small>Ảnh gửi nguyên bản; chỉ PDF được render theo DPI này.</small>
        </label>}
        {docs.length > 0 && <ol className="infer-docs" data-testid="infer-docs" aria-label="Tài liệu đã thêm">
          {docs.map((item) => <li key={item.id} className={item.id === activeId ? "active" : ""} data-testid={`infer-doc-${item.id}`}>
            <button type="button" className="infer-doc" aria-current={item.id === activeId ? "true" : undefined} onClick={() => open(item.id)}>
              <span className="infer-doc-name">{item.source?.name ?? "Chỉ prompt"}</span>{docStatus(item)}</button>
            <Tooltip title="Bỏ khỏi danh sách"><Button type="text" size="small" icon={<CloseOutlined />} aria-label={`Bỏ ${item.source?.name ?? "mục chỉ prompt"}`}
              onClick={() => remove(item.id)} /></Tooltip>
          </li>)}
        </ol>}</div>
      {settings && parameters}
      {error && <Alert data-testid="infer-input-error" type="error" showIcon message={error} />}
      <div className="infer-submit-area">
        {!ready && <p className="training-hint">{notReadyHint}</p>}
        {all.queued ? <Button danger icon={<PauseOutlined />} data-testid="infer-stop" onClick={stop}>Dừng hàng đợi ({all.queued} trang chờ)</Button>
          : all.running ? <Button type="primary" loading data-testid="infer-submit">Đang chạy {all.running} trang…</Button>
          : <Button type="primary" icon={<PlayCircleOutlined />} htmlType="submit" data-testid="infer-submit" disabled={!canRun || loading}>
            {multi ? `Chạy ${finished ? "lại " : ""}${whole ? `cả tài liệu (${pages.length} trang)` : `tất cả ${pages.length} trang`}` : finished ? "Chạy lại" : "Chạy infer"}</Button>}
      </div>
    </form>
    <section className="training-card infer-result" aria-live="polite" aria-busy={busy} data-testid="infer-result">
      <div className="infer-panel-heading"><span className="infer-panel-icon"><CheckCircleOutlined aria-hidden="true" /></span>
        <div><h3>Kết quả</h3><p>{multi ? `${counts.done}/${pages.length} trang xong${counts.running ? ` · ${counts.running} đang chạy` : ""}${counts.error ? ` · ${counts.error} lỗi` : ""}`
          : source ? source.name : "Phản hồi trực tiếp từ model."}</p></div>
        {multi && <Progress className="infer-queue-progress" percent={Math.round((finished / pages.length) * 100)} size="small"
          status={busy ? "active" : counts.error ? "exception" : "normal"} />}
        {!multi && result && <Tag color="success">{result.elapsed_ms.toLocaleString("vi-VN")} ms</Tag>}
      </div>
      {!doc ? <div className="infer-result-empty"><span className="infer-empty-icon"><ExperimentOutlined aria-hidden="true" /></span>
        <strong>Sẵn sàng cho lần thử đầu tiên</strong><p>Chọn model, nhập prompt rồi thêm ảnh hoặc PDF.<br />PDF được chạy lần lượt từng trang.</p></div>
      : !source ? <div className="infer-playground text-only">{sidePanel}</div>
      : <div className={`infer-playground${multi && thumbs ? " with-thumbs" : ""}`} style={{ "--infer-side": `${width}px` } as CSSProperties} data-testid="infer-boxes">
        {multi && thumbs && cache && <ol className="infer-thumbs" data-testid="infer-thumbs" aria-label="Các trang">
          {pages.map((item, index) => <Thumb key={index} cache={cache} page={index + 1} state={item} active={index === current} onOpen={() => go(index)} />)}
        </ol>}
        {imageUrl ? <InferCanvas url={imageUrl} alt={pageLabel} regions={regions} selection={selection} onSelect={select("canvas")}
          toolbar={<>
            {multi && <Tooltip title={thumbs ? "Ẩn hình thu nhỏ" : "Hiện hình thu nhỏ"}><Button size="small" type={thumbs ? "primary" : "default"} icon={<PicLeftOutlined />}
              aria-pressed={thumbs} aria-label="Hình thu nhỏ" data-testid="infer-thumbs-toggle"
              onClick={() => { setThumbs(!thumbs); remember("dh-infer-playground-thumbs", thumbs ? "0" : "1"); }} /></Tooltip>}
            {multi && <><Button size="small" icon={<LeftOutlined />} aria-label="Trang trước" data-testid="infer-page-prev" disabled={current === 0} onClick={() => go(current - 1)} />
              <span className="infer-canvas-title" data-testid="infer-page-label">{pageLabel}</span>
              <Button size="small" icon={<RightOutlined />} aria-label="Trang sau" data-testid="infer-page-next" disabled={current === pages.length - 1} onClick={() => go(current + 1)} /></>}
            {!multi && <span className="infer-canvas-title">{pageLabel}</span>}
          </>}>{notice}</InferCanvas>
          : <div className="infer-canvas infer-canvas-loading">{pageError ? <Alert type="error" showIcon message={pageError} /> : <Spin />}</div>}
        <div className="infer-resizer" role="separator" aria-orientation="vertical" aria-label="Kéo để đổi độ rộng" onPointerDown={startResize} />
        {sidePanel}
      </div>}
    </section>
  </div>;
}
