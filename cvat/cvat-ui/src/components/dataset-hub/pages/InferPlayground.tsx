import { useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import { Alert, Button, InputNumber, Progress, Segmented, Spin, Tag, Tooltip } from "antd";
import { CheckCircleOutlined, ExperimentOutlined, LeftOutlined, PauseOutlined, PicLeftOutlined, PlayCircleOutlined, RedoOutlined,
  RightOutlined, CloudUploadOutlined, SettingOutlined } from "@ant-design/icons";
import AnnotationContent, { hasAnnotationHtml } from "components/common/annotation-content";
import { getPlaygroundPage, keepPlaygroundPdf } from "../api/client";
import type { InferResult, InferTask, PlaygroundPdf } from "../api/client";
import InferBlocks from "./InferBlocks";
import InferCanvas, { NO_SELECTION, useSideWidth } from "./InferCanvas";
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

/**
 * The playground: one image or a whole PDF, run page by page and shown as image + blocks. Nothing is saved;
 * the PDF stays on the server for a few hours so pages can be read without uploading it again.
 */
export default function InferPlayground({ fields, parameters, summary, task, ready, notReadyHint, run, onBusyChange }: {
  fields: ReactNode; parameters: ReactNode; summary: string; task: InferTask; ready: boolean; notReadyHint: string;
  run: (image: string | null) => Promise<InferResult>; onBusyChange: (busy: boolean) => void;
}) {
  const [source, setSource] = useState<Source | null>(null);
  const [pages, setPages] = useState<PageState[]>([IDLE]);
  const [current, setCurrent] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [selection, setSelection] = useState<Selection>(NO_SELECTION);
  const [side, setSide] = useState<"rendered" | "raw">(() => remembered("dh-infer-playground-side", "rendered") === "raw" ? "raw" : "rendered");
  const [thumbs, setThumbs] = useState(() => remembered("dh-infer-playground-thumbs", "1") === "1");
  const [dpi, setDpi] = useState(() => Number(remembered("dh-infer-pdf-dpi", "200")) || 200);
  const [settings, setSettings] = useState(() => remembered("dh-infer-playground-settings", "0") === "1");
  const [width, startResize] = useSideWidth("dh-infer-result-width", 440);
  const inFlight = useRef(new Set<number>());
  const generation = useRef(0);
  const latestRun = useRef(run);
  latestRun.current = run;

  const pdf = source?.kind === "pdf" ? source.pdf : null;
  // A new dpi is a new set of page images; results already shown stay until the page is run again.
  const cache = useMemo(() => pdf ? new PageCache(pdf.id, dpi) : null, [pdf?.id, dpi]);
  useEffect(() => () => cache?.close(), [cache]);
  const [pageUrl, pageError] = usePage(cache, current + 1);
  // Until the 200 dpi page arrives, the thumbnail stands in for it so a click shows the page at once.
  const imageUrl = source?.kind === "image" ? source.url : pageUrl || cache?.peek(current + 1, THUMB_WIDTH) || "";
  const page = pages[current] ?? IDLE;
  const counts = { done: 0, error: 0, running: 0, queued: 0, idle: 0 };
  pages.forEach((item) => { counts[item.status] += 1; });
  const busy = counts.running + counts.queued > 0;
  const boxes = task !== "question-answering";
  const canRun = ready && (!boxes || !!source);

  useEffect(() => { onBusyChange(busy); }, [busy]);
  useEffect(() => () => onBusyChange(false), []);
  useEffect(() => { setSelection(NO_SELECTION); }, [current, source]);
  useEffect(() => {
    // Fetch the neighbours ahead so ‹ › and ←/→ open them at once.
    [current, current + 2].filter((page) => page >= 1 && page <= pages.length).forEach((page) => { cache?.get(page).catch(() => undefined); });
  }, [cache, current]);

  // The queue: whenever a slot is free, start the page on screen if it waits, otherwise the first waiting page.
  useEffect(() => {
    const free = WORKERS - inFlight.current.size;
    if (free <= 0) return;
    const order = [current, ...pages.map((_, index) => index)].filter((index, position, all) => all.indexOf(index) === position);
    const picks = order.filter((index) => pages[index]?.status === "queued" && !inFlight.current.has(index)).slice(0, free);
    if (!picks.length) return;
    picks.forEach((index) => inFlight.current.add(index));
    setPages((items) => items.map((item, index) => picks.includes(index) ? { status: "running" } : item));
    picks.forEach((index) => { void work(index, source, cache, generation.current); });
  }, [pages, current]);

  async function work(index: number, from: Source | null, pageCache: PageCache | null, ticket: number): Promise<void> {
    let next: PageState;
    try {
      const image = !from ? null : from.kind === "image" ? from.url : await dataUrl((await pageCache!.get(index + 1)).blob);
      next = { status: "done", result: await latestRun.current(image) };
    } catch (reason) { next = { status: "error", error: message(reason) }; }
    if (ticket !== generation.current) return;
    inFlight.current.delete(index);
    setPages((items) => items.map((item, position) => position === index ? next : item));
  }

  function load(next: Source | null, n: number): void {
    generation.current += 1;
    inFlight.current = new Set();
    setSource(next); setCurrent(0); setError("");
    // A new file runs at once when the model and prompt are ready, like the IDP webapp.
    const start: PageState = ready && (!boxes || !!next) && next ? { status: "queued" } : IDLE;
    setPages(Array.from({ length: n }, () => start));
  }
  async function fileSelected(file: File | undefined): Promise<void> {
    setError("");
    if (!file) { load(null, 1); return; }
    if (file.size > MAX_UPLOAD) { setError("File vượt quá 50 MB."); return; }
    if (file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf")) {
      setLoading(true);
      try { const kept = await keepPlaygroundPdf(file); load({ kind: "pdf", name: file.name, pdf: kept }, kept.n_pages); }
      catch (reason) { setError(message(reason)); }
      finally { setLoading(false); }
      return;
    }
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) { setError("Chỉ nhận PDF, PNG, JPG, WEBP."); return; }
    try { load({ kind: "image", name: file.name, url: await imageForInfer(file) }, 1); }
    catch (reason) { setError(message(reason)); }
  }
  function runAll(): void {
    setPages((items) => items.map((item) => item.status === "running" ? item : { status: "queued" }));
  }
  function runPage(index: number): void {
    setPages((items) => items.map((item, position) => position === index && item.status !== "running" ? { status: "queued" } : item));
  }
  function stop(): void {
    setPages((items) => items.map((item) => item.status === "queued" ? IDLE : item));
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

  const notice = page.status === "running" ? <div className="infer-canvas-notice" role="status"><Spin size="small" /> Đang chạy trang này…</div>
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
        {result && <small>{boxes ? `${result.regions.length} khối · ` : ""}{(result.elapsed_ms / 1000).toLocaleString("vi-VN", { maximumFractionDigits: 1 })} s</small>}
        {result && <Tooltip title="Chạy lại trang này với cấu hình hiện tại"><Button size="small" icon={<RedoOutlined />} aria-label="Chạy lại trang này"
          data-testid="infer-rerun-page" disabled={!canRun || page.status === "running" || page.status === "queued"} onClick={() => runPage(current)} /></Tooltip>}
      </div>
      {result?.truncated && <Alert type="warning" showIcon data-testid="infer-truncated" message="Model dừng ở giới hạn token; chỉ hiển thị các khối đã hoàn chỉnh." />}
    </div>
    {!result ? <p className="infer-blocks-empty">{page.status === "error" ? page.error : page.status === "running" || page.status === "queued" ? "Đang chờ kết quả…" : "Chưa có kết quả cho trang này."}</p>
      : boxes ? <InferBlocks regions={regions} selection={selection} onSelect={select("list")} raw={side === "raw"} />
      : side === "raw" ? <pre className="infer-raw-text" data-testid="infer-raw">{result.text}</pre>
      : <div className="infer-answer">{hasAnnotationHtml(result.text) ? <AnnotationContent content={result.text} /> : <p>{result.text}</p>}</div>}
  </aside>;

  return <div className="infer-columns infer-playground-columns">
    <form className="training-card infer-form infer-input-card" data-testid="infer-input" onSubmit={(event) => { event.preventDefault(); runAll(); }}>
      <div className="infer-panel-heading"><span className="infer-panel-icon"><ExperimentOutlined aria-hidden="true" /></span>
        <div><h3>Đầu vào</h3><p>{settings ? "Chọn bài toán và ảnh hoặc PDF cần thử. Không lưu kết quả." : summary}</p></div>
        <Tooltip title={settings ? "Ẩn prompt, DPI và tham số" : "Hiện prompt, DPI và tham số"}>
          <Button size="small" type={settings ? "primary" : "default"} icon={<SettingOutlined />} data-testid="infer-settings-toggle" aria-pressed={settings}
            aria-label="Prompt, DPI và tham số" onClick={() => { setSettings(!settings); remember("dh-infer-playground-settings", settings ? "0" : "1"); }} />
        </Tooltip></div>
      {settings && fields}
      <div className="infer-image-field"><span>Ảnh hoặc PDF <span className="infer-field-optional">{boxes ? "Bắt buộc" : "Tuỳ chọn"}</span></span>
        <label className="infer-upload" htmlFor="infer-image"><CloudUploadOutlined aria-hidden="true" />
          <span><strong>{loading ? "Đang tải PDF lên…" : source ? source.name : "Click để tải lên hoặc kéo thả"}</strong>
            <small>{pdf ? `${pdf.n_pages} trang` : "PDF, PNG, JPG, WEBP (tối đa 50 MB)"}</small></span>
          <input id="infer-image" data-testid="infer-image" type="file" accept="image/png,image/jpeg,image/webp,application/pdf,.pdf"
            aria-required={boxes} disabled={loading} onChange={(event) => void fileSelected(event.target.files?.[0])} />
        </label>
        {settings && <label className="infer-dpi" htmlFor="infer-dpi">DPI khi render PDF
          <InputNumber id="infer-dpi" data-testid="infer-dpi" size="small" min={72} max={600} step={50} value={dpi}
            onChange={(value) => { if (value) { setDpi(value); remember("dh-infer-pdf-dpi", String(value)); } }} />
          <small>Ảnh gửi nguyên bản; chỉ PDF được render theo DPI này.</small>
        </label>}</div>
      {settings && parameters}
      {error && <Alert data-testid="infer-input-error" type="error" showIcon message={error} />}
      <div className="infer-submit-area">
        {!ready && <p className="training-hint">{notReadyHint}</p>}
        {counts.queued ? <Button danger icon={<PauseOutlined />} data-testid="infer-stop" onClick={stop}>Dừng hàng đợi ({counts.queued} trang chờ)</Button>
          : counts.running ? <Button type="primary" loading data-testid="infer-submit">Đang chạy {counts.running} trang…</Button>
          : <Button type="primary" icon={<PlayCircleOutlined />} htmlType="submit" data-testid="infer-submit" disabled={!canRun || loading}>
            {multi ? `Chạy ${finished ? "lại " : ""}tất cả ${pages.length} trang` : finished ? "Chạy lại" : "Chạy infer"}</Button>}
      </div>
    </form>
    <section className="training-card infer-result" aria-live="polite" aria-busy={busy} data-testid="infer-result">
      <div className="infer-panel-heading"><span className="infer-panel-icon"><CheckCircleOutlined aria-hidden="true" /></span>
        <div><h3>Kết quả</h3><p>{multi ? `${counts.done}/${pages.length} trang xong${counts.running ? ` · ${counts.running} đang chạy` : ""}${counts.error ? ` · ${counts.error} lỗi` : ""}`
          : "Phản hồi trực tiếp từ model."}</p></div>
        {multi && <Progress className="infer-queue-progress" percent={Math.round((finished / pages.length) * 100)} size="small"
          status={busy ? "active" : counts.error ? "exception" : "normal"} />}
        {!multi && result && <Tag color="success">{result.elapsed_ms.toLocaleString("vi-VN")} ms</Tag>}
      </div>
      {!source && !result && page.status === "idle" ? <div className="infer-result-empty"><span className="infer-empty-icon"><ExperimentOutlined aria-hidden="true" /></span>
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
