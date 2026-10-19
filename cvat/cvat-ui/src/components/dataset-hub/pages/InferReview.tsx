import { useEffect, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Drawer, Input, InputNumber, Modal, Progress, Select, Spin, Tag, Tooltip,
} from "antd";
import {
  CheckOutlined, CloudUploadOutlined, DeleteOutlined, LeftOutlined, PlayCircleOutlined, PlusOutlined, RedoOutlined,
  RightOutlined,
  RollbackOutlined, SaveOutlined, SearchOutlined, StopOutlined, UndoOutlined, UploadOutlined,
} from "@ant-design/icons";
import {
  applyWorkspaceUpdate, cancelInferRun, commitIngest, createInferRun, getImageUrl, getInferRun, getInferRunItem,
  getWorkingState,
  listInferRuns, prioritizeInferRunItem, retryInferRunItem, reviewInferRunItem, searchDatasets, splitPdf, uploadDirect,
} from "../api/client";
import type {
  InferReviewStatus, InferRun, InferRunItem, InferRunItemResult, InferRunTask, InferTask, PredictedRegion,
} from "../api/client";
import { uuid4 } from "../uuid";
import InferBlocks from "./InferBlocks";
import InferCanvas, { NO_SELECTION, useSideWidth } from "./InferCanvas";
import type { Selection } from "./InferCanvas";

export type BatchEndpoint = { preset: string | null; url: string | null; model: string | null };
type Filter = "all" | Exclude<InferReviewStatus, "removed">;
type Group = { name: string; items: InferRunItem[] };

const FILTERS: [Filter, string][] = [["all", "Tất cả"], ["new", "Chưa duyệt"], ["edited", "Đã sửa"], ["verified",
  "Đã duyệt"]];
const REVIEW: Record<InferReviewStatus, [string, string]> = {
  new: ["Chưa duyệt", "default"],
  edited: ["Đã sửa", "warning"],
  verified: ["Đã duyệt", "success"],
  removed:
     ["Đã xoá", "default"],
};
const RUN_STATUS: Record<InferRun["status"], string> = {
  running: "đang chạy", merging: "đang hoàn tất", done: "đã chạy xong", failed: "lỗi", cancelled: "đã dừng",
};
const INFERENCE: Record<InferRunItem["status"], string> = {
  pending: "chờ chạy", claimed: "đang chạy", done: "", failed: "lỗi",
};
const SOURCE = "infer-upload";
const SHOWN_GROUPS = 2000;
const collator = new Intl.Collator("vi", { numeric: true, sensitivity: "base" });
const isPdf = (file: File): boolean => file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
const isOpen = (run: InferRun | undefined): boolean => run?.status === "running" || run?.status === "merging";
const message = (reason: unknown): string => (reason instanceof Error ? reason.message : String(reason));

function pageOf(name: string): { base: string; page: number } {
  const match = /^(.*)#page=(\d+)$/.exec(name);
  return match ? { base: match[1], page: Number(match[2]) } : { base: name, page: 0 };
}

// PDF pages ("file.pdf#page=N") are one row with page chips; everything else is one row per image.
function groupItems(items: InferRunItem[]): Group[] {
  const groups = new Map<string, InferRunItem[]>();
  for (const item of items) {
    if (item.review_status === "removed") continue;
    const { base } = pageOf(item.original_name);
    groups.set(base, [...(groups.get(base) ?? []), item]);
  }
  return [...groups].map(([name, list]) => ({
    name,
    items: list.sort((a, b) => pageOf(a.original_name).page -
     pageOf(b.original_name).page),
  }))
    .sort((a, b) => collator.compare(a.name, b.name));
}

function groupStatus(items: InferRunItem[]): InferReviewStatus {
  if (items.every((item) => item.review_status === "verified")) return "verified";
  return items.some((item) => item.review_status !== "new") ? "edited" : "new";
}

function remembered(key: string): string {
  try { return localStorage.getItem(key) ?? ""; } catch { return ""; }
}

export default function InferReview({
  endpoint, keyTyped, task, prompt, maxTokens, config,
}: {
  endpoint: BatchEndpoint | null; keyTyped: boolean; task: InferTask; prompt: string; maxTokens: number; config:
  ReactNode;
}): React.JSX.Element {
  const cache = useQueryClient();
  const [datasetId, setDatasetId] = useState(() => remembered("dh-infer-batch-dataset"));
  const [query, setQuery] = useState("");
  const [runId, setRunId] = useState("");
  const [hash, setHash] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [dpi, setDpi] = useState(200);
  const [progress, setProgress] = useState("");
  const [uploadError, setUploadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [saving, setSaving] = useState(false);
  const [draft, setDraft] = useState<PredictedRegion[] | null>(null);
  const [selection, setSelection] = useState<Selection>(NO_SELECTION);
  const [width, startResize] = useSideWidth("dh-infer-review-width", 460);
  const keys = useRef<(event: KeyboardEvent) => void>(() => undefined);

  const datasets = useQuery({
    queryKey: ["datasets", "infer-picker", query],
    queryFn: ({ signal }) => searchDatasets({ query: query || null, limit: 50 }, signal),
  });
  const runs = useQuery({
    queryKey: ["mlops", "infer-runs", "dataset", datasetId],
    enabled: !!datasetId,
    queryFn: ({ signal }) => listInferRuns(datasetId, signal),
    refetchInterval: (state) => (state.state.data?.some(isOpen) ? 5000 : false),
  });
  const selectedRun = runId || runs.data?.[0]?.run_id || "";
  const run = useQuery({
    queryKey: ["mlops", "infer-runs", selectedRun],
    enabled: !!selectedRun,
    queryFn: ({ signal }) => getInferRun(selectedRun, signal),
    refetchInterval: (state) => (isOpen(state.state.data) || (state.state.data &&
       state.state.data.n_verified > state.state.data.n_saved) ? 3000 : false),
  });
  const item = useQuery({
    queryKey: ["mlops", "infer-runs", selectedRun, "items", hash],
    enabled: !!selectedRun && !!hash,
    queryFn: ({ signal }) => getInferRunItem(selectedRun, hash, signal),
    refetchInterval: (state) => (state.state.data && ["pending", "claimed"].includes(state.state.data.status) ?
      3000 : false),
  });
  const image = useQuery({
    queryKey: ["images", hash, "url"],
    enabled: !!hash,
    staleTime: 4 * 60 * 1000,
    queryFn: ({ signal }) => getImageUrl(hash, signal),
  });
  const start = useMutation({
    mutationFn: () => createInferRun({
      dataset_id: datasetId, ...endpoint!, task: task as InferRunTask, prompt, max_tokens: maxTokens,
    }),
    onSuccess: (created) => started(created.run_id),
  });
  const cancel = useMutation({
    mutationFn: cancelInferRun,
    onSuccess: () => cache.invalidateQueries({
      queryKey:
     ["mlops", "infer-runs"],
    }),
  });

  const detail = run.data;
  const groups = groupItems(detail?.items ?? []);
  const matches = (target: InferRunItem): boolean => (filter === "all" || target.review_status === filter) &&
    (!search || target.original_name.toLowerCase().includes(search.toLowerCase()));
  const visible = groups.filter((group) => group.items.some((target) => matches(target) ||
     target.content_sha256 === hash));
  const order = visible.flatMap((group) => group.items.filter((target) => matches(target) ||
     target.content_sha256 === hash));
  const current = detail?.items.find((target) => target.content_sha256 === hash);
  const currentGroup = groups.find((group) => group.items.some((target) => target.content_sha256 === hash));
  const result: InferRunItemResult | undefined = item.data?.content_sha256 === hash ? item.data : undefined;
  const model = result ? result.edited_regions ?? result.regions ?? [] : [];
  const regions = draft ?? model;
  const editable = result?.status === "done" && current?.review_status !== "removed";
  const counts = Object.fromEntries(FILTERS.map(([key]) => [key, groups.flatMap((group) => group.items)
    .filter((target) => key === "all" || target.review_status === key).length])) as Record<Filter, number>;

  useEffect(() => {
    // Open the first image of a run so the workspace is never empty.
    if (detail && !current && order.length) go(order[0], false);
  }, [detail?.run_id, current, order.length]);
  useEffect(() => {
    const listener = (event: KeyboardEvent): void => keys.current(event);
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);
  useEffect(() => {
    if (!draft) return undefined;
    const warn = (event: BeforeUnloadEvent): void => { event.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [!!draft]);

  function started(created: string): void {
    setRunId(created); setHash(""); setDraft(null); setCreating(false); setFilter("all");
    void cache.invalidateQueries({ queryKey: ["mlops", "infer-runs"] });
  }
  function select(from: Selection["from"]) {
    return (index: number | null): void => setSelection((value) => ({ index, from, seq: value.seq + 1 }));
  }
  async function review(body: Parameters<typeof reviewInferRunItem>[2], target = hash): Promise<InferRunItemResult |
     null> {
    setActionError(""); setSaving(true);
    try {
      const updated = await reviewInferRunItem(selectedRun, target, body);
      cache.setQueryData(["mlops", "infer-runs", selectedRun, "items", target], updated);
      await cache.invalidateQueries({ queryKey: ["mlops", "infer-runs", selectedRun], exact: true });
      void cache.invalidateQueries({ queryKey: ["mlops", "infer-runs", "dataset", datasetId] });
      return updated;
    } catch (reason) { setActionError(message(reason)); return null; } finally { setSaving(false); }
  }
  async function saveDraft(): Promise<boolean> {
    if (!draft) return true;
    const updated = await review({ regions: draft });
    if (updated) setDraft(null);
    return !!updated;
  }
  // Leaving an image keeps its edits: they are saved first, like the KIE review in IDP-Training-Pipeline.
  async function go(target: InferRunItem, save = true): Promise<void> {
    if (save && target.content_sha256 !== hash && !(await saveDraft())) return;
    setHash(target.content_sha256); setDraft(null); setSelection(NO_SELECTION); setActionError("");
    if (target.status === "pending") {
      void prioritizeInferRunItem(selectedRun, target.content_sha256)
        .then(() => cache.invalidateQueries({ queryKey: ["mlops", "infer-runs", selectedRun], exact: true }));
    }
  }
  function step(delta: number): void {
    const index = order.findIndex((target) => target.content_sha256 === hash);
    const next = order[index + delta];
    if (next) void go(next);
  }
  async function verify(): Promise<void> {
    const updated = await review(draft ? { regions: draft, review_status: "verified" } : { review_status: "verified" });
    if (!updated) return;
    setDraft(null);
    const index = order.findIndex((target) => target.content_sha256 === hash);
    const next = [...order.slice(index + 1), ...order.slice(0, index)].find((target) => target.review_status !==
       "verified");
    if (next) void go(next, false);
  }
  function revert(): void {
    Modal.confirm({
      title: "Khôi phục kết quả của model?",
      content: "Mọi chỉnh sửa trên ảnh này sẽ bị bỏ.",
      okText: "Khôi phục",
      cancelText: "Huỷ",
      onOk: async () => { if (await review({ revert: true })) setDraft(null); },
    });
  }
  function remove(targets: InferRunItem[], label: string): void {
    Modal.confirm({
      title: `Xoá ${label} khỏi lần chạy và khỏi dataset?`,
      okText: "Xoá",
      okType: "danger",
      cancelText: "Huỷ",
      content:
         `${targets
           .length} ảnh sẽ bị bỏ khỏi bản đang làm của dataset và không được lưu làm mẫu. Chỉ khôi phục được qua phiên bản dataset.`,
      onOk: async () => {
        setActionError("");
        try {
          const state = await getWorkingState(datasetId);
          if (state.reverting_to) {
            throw new Error(
              "Dataset đang có cập nhật hoặc khôi phục dở; mở dataset để hoàn tất trước.");
          }
          const hashes = targets.map((target) => target.content_sha256);
          await applyWorkspaceUpdate(datasetId, {
            update_id: uuid4(), expected_generation: state.generation, remove_hashes: hashes, annotation_set_ids: [],
          });
          for (const target of hashes) await reviewInferRunItem(selectedRun, target, { review_status: "removed" });
          if (hashes.includes(hash)) {
            const index = order.findIndex((target) => target.content_sha256 === hash);
            const next = [...order.slice(index + 1), ...order.slice(0, index)].find((target) => !hashes.includes(
              target.content_sha256));
            setDraft(null);
            if (next) void go(next, false); else setHash("");
          }
          await cache.invalidateQueries({ queryKey: ["mlops", "infer-runs"] });
        } catch (reason) { setActionError(message(reason)); }
      },
    });
  }
  async function retry(): Promise<void> {
    setActionError("");
    try {
      await retryInferRunItem(selectedRun, hash);
      setDraft(null);
      await cache.invalidateQueries({ queryKey: ["mlops", "infer-runs", selectedRun] });
    } catch (reason) { setActionError(message(reason)); }
  }
  // Same path as the dataset's update dialog: land, commit pages, apply to the working copy, then run only
  // these images.
  async function addAndRun(): Promise<void> {
    setUploadError("");
    try {
      const state = await getWorkingState(datasetId);
      if (state.reverting_to) {
        throw new Error(
          "Dataset đang có cập nhật hoặc khôi phục dở; mở dataset để hoàn tất trước.");
      }
      const hashes: string[] = [];
      const images = files.filter((file) => !isPdf(file));
      for (let offset = 0; offset < images.length; offset += 20) {
        setProgress(`Đang tải ảnh ${offset + 1}–${Math.min(offset + 20, images.length)}/${images.length}`);
        const landed = await uploadDirect(datasetId, SOURCE, images.slice(offset, offset + 20), false);
        const report = await commitIngest({
          dataset_id: datasetId,
          batch_id: uuid4(),
          source_system: SOURCE,
          items: landed.items.map(({ landing_key, original_name }) => ({ landing_key, original_name })),
        });
        const failed = report.items.filter((entry) => entry.status === "quarantined");
        if (failed.length) {
          throw new Error(`Có ${failed.length} ảnh bị loại: ${failed.map((entry) => `${entry.original_name}: ${entry
            .error}`).join("; ")}`);
        }
        hashes.push(...report.items.flatMap((entry) => (entry.content_sha256 ? [entry.content_sha256] : [])));
      }
      const pdfs = files.filter(isPdf);
      for (const [index, pdf] of pdfs.entries()) {
        setProgress(`Đang tách trang PDF ${index + 1}/${pdfs.length}: ${pdf.name}`);
        const [landed] = (await uploadDirect(datasetId, SOURCE, [pdf], false)).items;
        if (!landed) throw new Error(`Upload ${pdf.name} không trả về file đã lưu.`);
        const split = await splitPdf({
          dataset_id: datasetId,
          source_system: SOURCE,
          landing_key: landed.landing_key,
          original_name: pdf.name,
          created_by: "infer",
          dpi,
        });
        if (split.n_images_quarantined) {
          throw new Error(
            `${pdf.name}: ${split.n_images_quarantined}/${split.n_pages} trang không đọc được.`);
        }
        hashes.push(...split.content_sha256s);
      }
      setProgress("Đang đưa ảnh vào bản đang làm của dataset");
      await applyWorkspaceUpdate(datasetId, {
        update_id: uuid4(), expected_generation: state.generation, remove_hashes: [], annotation_set_ids: [],
      });
      setProgress("Đang tạo lần chạy");
      const created = await createInferRun({
        dataset_id: datasetId,
        ...endpoint!,
        task: task as InferRunTask,
        prompt,
        max_tokens: maxTokens,
        content_sha256s: [...new Set(hashes)],
      });
      setFiles([]);
      started(created.run_id);
    } catch (reason) { setUploadError(message(reason)); } finally { setProgress(""); }
  }
  function chooseDataset(value: string): void {
    setDatasetId(value); setRunId(""); setHash(""); setDraft(null); start.reset();
    try { localStorage.setItem("dh-infer-batch-dataset", value); } catch { /* Chỉ mất phần ghi nhớ. */ }
  }
  async function chooseRun(value: string): Promise<void> {
    if (!(await saveDraft())) return;
    setRunId(value); setHash(""); setDraft(null);
  }

  keys.current = (event: KeyboardEvent): void => {
    const target = event.target as HTMLElement;
    if (target.closest(".ant-modal, .ant-drawer")) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      if (draft) { event.preventDefault(); void saveDraft(); }
      return;
    }
    if (target.closest("input, textarea, select, [contenteditable='true'], .ant-select") || event.ctrlKey ||
       event.metaKey || event.altKey) return;
    if (event.key === "ArrowRight") { event.preventDefault(); step(1); } else if (event.key === "ArrowLeft") {
      event.preventDefault(); step(-1);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      if (!regions.length) return;
      event.preventDefault();
      const from = selection.index ?? (event.key === "ArrowDown" ? -1 : regions.length);
      select("key")(Math.min(regions.length - 1, Math.max(0, from + (event.key === "ArrowDown" ? 1 : -1))));
    } else if (event.key.toLowerCase() === "c" && editable && !saving) void verify();
    else if (event.key === "Escape") select("key")(null);
    else if ((event.key === "Delete" || event.key === "Backspace") && editable && selection.index !== null) {
      setDraft(regions.filter((_, index) => index !== selection.index)); select("key")(null);
    }
  };

  const blocker = !endpoint ? "Chọn preset hoặc nhập URL và model của endpoint." :
    keyTyped ? "Chạy hàng loạt không dùng API key nhập tay; hãy dùng preset có key trên server." :
      task === "question-answering" ? "Chọn bài toán box (Document Layout, Object hoặc Text Detection)." :
        !prompt.trim() ? "Nhập prompt." : !datasetId ? "Chọn dataset." : "";
  const finished = detail ? detail.n_done + detail.n_failed : 0;
  const status = current?.review_status ?? "new";
  const pageIndex = currentGroup && currentGroup.items.length > 1 ? currentGroup.items.findIndex((target) => target
    .content_sha256 === hash) : -1;
  const datasetName = datasets.data?.items.find((entry) => entry.dataset_id === datasetId)?.pretty_name;

  return <section className="infer-review" data-testid="infer-batch" aria-label="Duyệt kết quả infer">
    <div className="infer-runbar">
      <label htmlFor="infer-batch-dataset">Dataset<Select id="infer-batch-dataset" data-testid=
        "infer-batch-dataset" showSearch filterOption={false}
      value={datasetId || undefined} placeholder="Tìm dataset" loading={datasets.isFetching} onSearch={setQuery}
      onChange={chooseDataset}
      options={datasets.data?.items.map((entry) => ({
        value: entry.dataset_id,
        label:
           `${entry.pretty_name} · ${entry.owner}/${entry.slug}`,
      }))} /></label>
      <label htmlFor="infer-batch-run">Lần chạy<Select id="infer-batch-run" data-testid="infer-batch-run" value={
        selectedRun || undefined}
      placeholder={datasetId ? "Chưa có lần chạy" : "Chọn dataset trước"} disabled={!runs.data?.length} onChange={
        (value: string) => { void chooseRun(value); }}
      options={runs.data?.map((entry) => ({
        value: entry.run_id,
        label: `${new Date(entry.created_at).toLocaleString("vi-VN")} · ${entry.model} · ` +
          `${entry.n_verified}/${entry.n_total} đã duyệt · ${RUN_STATUS[entry.status]}`,
      }))} /></label>
      {detail && <div className="infer-runbar-progress" data-testid="infer-batch-progress">
        <Progress percent={Math.floor((finished / Math.max(1, detail.n_total)) * 100)} size="small" showInfo={false}
          status={detail.status === "failed" ? "exception" : isOpen(detail) ? "active" : undefined} />
        <span><strong>{finished}/{detail.n_total}</strong> đã chạy{detail.n_failed ? ` · ${detail.n_failed} lỗi` : ""}
          {" · "}<strong>{detail.n_verified}</strong> đã duyệt{detail.n_verified > detail.n_saved ?
            ` (đang lưu ${detail.n_verified - detail.n_saved})` : ""}</span>
      </div>}
      <div className="infer-runbar-actions">
        {detail?.status === "running" && <Button danger icon={<StopOutlined />} data-testid="infer-batch-cancel"
          loading={cancel.isPending}
          onClick={() => cancel.mutate(detail.run_id)}>Dừng</Button>}
        {detail?.verified_set_id && <Link to={`/datasets/${encodeURIComponent(detail.dataset_id)}`}>Mở dataset</Link>}
        <Button type="primary" icon={<PlusOutlined />} data-testid="infer-batch-new" onClick={() => setCreating(
          true)}>Lần chạy mới</Button>
      </div>
    </div>
    {(runs.error || run.error || datasets.error || cancel.error) && <Alert type="error" showIcon data-testid=
      "infer-batch-error"
    message={(runs.error ?? run.error ?? datasets.error ?? cancel.error)!.message} />}
    {detail?.error_msg && <Alert type={detail.status === "failed" ? "error" : "warning"} showIcon message={
      detail.error_msg} />}
    {detail?.sync_error && <Alert type="error" showIcon message={
      `Chưa lưu được ảnh đã duyệt vào dataset, sẽ thử lại: ${detail.sync_error}`} />}

    {!detail ? <div className="infer-review-empty">
      <p>{!datasetId ? "Chọn dataset để xem các lần chạy." : runs.isPending || run.isPending ? "Đang tải…" :
        "Dataset này chưa có lần chạy."}</p>
      <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>Lần chạy mới</Button>
    </div> : <div className="infer-review-grid" style={{ "--infer-side": `${width}px` } as CSSProperties}>
      <aside className="infer-files" aria-label="Danh sách file">
        <div className="infer-filters" role="group" aria-label="Lọc theo trạng thái duyệt">
          {FILTERS.map(([key, label]) => <button type="button" key={key} className={filter === key ? "active" : ""}
            aria-pressed={filter === key}
            data-testid={`infer-filter-${key}`} onClick={() => setFilter(key)}>{label}<span>{counts[key]}
            </span></button>)}
        </div>
        <Input size="small" allowClear prefix={<SearchOutlined />} placeholder="Tìm theo tên file" value={search}
          onChange={(event) => setSearch(event.target.value)} />
        <ul className="infer-file-list" data-testid="infer-batch-items">
          {visible.slice(0, SHOWN_GROUPS).map((group) => {
            const active = group === currentGroup;
            const reviewState = groupStatus(group.items);
            const single = group.items.length === 1 ? group.items[0] : null;
            return <li key={group.name} className={active ? "active" : ""}>
              <div className="infer-file-row">
                <button type="button" className="infer-file-open" aria-current={active} onClick={() => {
                  void go(group.items.find(matches) ?? group.items[0]);
                }}>
                  <span className={`infer-dot ${reviewState}`} title={REVIEW[reviewState][0]} />
                  <span className="infer-file-name" title={group.name}>{group.name}</span>
                  {single ? single.status !== "done" && <small className={`infer-run-state ${single.status}`}>{
                    INFERENCE[single.status]}</small> :
                    <small>{group.items.filter((target) => target.review_status === "verified").length}/{
                      group.items.length} tr</small>}
                </button>
                <Tooltip title="Xoá khỏi lần chạy và dataset"><button type="button" className="infer-file-remove"
                  aria-label={`Xoá ${group.name}`}
                  onClick={() => remove(group.items, group.items.length > 1 ?
                    `${group.name} (${group.items.length} trang)` : group.name)}>×</button></Tooltip>
              </div>
              {active && group.items.length > 1 && <div className="infer-pages" role="group" aria-label="Trang">
                {group.items.map((target) => <button type="button" key={target.content_sha256}
                  className={`infer-page-chip ${target.review_status}${target.content_sha256 === hash ? " current" :
                    ""}`}
                  aria-current={target.content_sha256 === hash} title={
                    `${REVIEW[target.review_status][0]}${INFERENCE[target.status] ?
                      ` · ${INFERENCE[target.status]}` : ""}`}
                  onClick={() => { void go(target); }}>{pageOf(target.original_name).page}<i className={
                    `infer-run-dot ${target.status}`} /></button>)}
              </div>}
            </li>;
          })}
          {!visible.length && <li className="infer-file-empty">Không có file nào khớp bộ lọc.</li>}
          {visible.length > SHOWN_GROUPS && <li className="infer-file-empty">Hiển thị {SHOWN_GROUPS}/{
            visible.length} file; dùng ô tìm kiếm để thu hẹp.</li>}
        </ul>
        <p className="infer-shortcuts">← → file · ↑ ↓ khối · C duyệt · Del xoá khối · Ctrl+S lưu · Esc bỏ chọn</p>
      </aside>

      <div className="infer-review-center">
        {!current ? <div className="infer-review-empty"><p>Chọn một file ở danh sách bên trái.</p></div> :
          image.error ? <Alert type="error" showIcon message={image.error.message} /> :
            !image.data ? <div className="infer-review-empty"><Spin /></div> :
              <InferCanvas url={image.data.url} alt={current.original_name} regions={result?.status === "done" ?
                regions : []}
              selection={selection} onSelect={select("canvas")} editable={editable} onChange={setDraft}
              toolbar={<>
                <Button size="small" icon={<LeftOutlined />} aria-label="File trước" disabled={
                  order[0]?.content_sha256 === hash} onClick={() => step(-1)} />
                <Button size="small" icon={<RightOutlined />} aria-label="File sau" disabled={order[order.length -
                     1]?.content_sha256 === hash} onClick={() => step(1)} />
                <span className="infer-canvas-title" title={current.original_name}>{currentGroup?.name ??
                     current.original_name}</span>
                {pageIndex >= 0 && <span className="infer-canvas-meta">trang {pageIndex + 1}/{
                  currentGroup!.items.length}</span>}
              </>}>
                {result && result.status !== "done" && <div className={`infer-canvas-notice ${result.status}`} role=
                  "status">
                  {result.status === "failed" ? <><span>Model lỗi trên ảnh này: {result.error_msg}</span>
                    <Button size="small" icon={<RedoOutlined />} onClick={() => { void retry(); }}
                    >Chạy lại</Button></> :
                    result.status === "claimed" ? <><Spin size="small" /> Model đang xử lý ảnh này…</> :
                      "Đã đưa ảnh này lên đầu hàng đợi; kết quả hiện khi model chạy xong."}
                </div>}
              </InferCanvas>}
        {result?.status === "done" && <div className="infer-statusbar">
          <span>{regions.length} khối</span>
          {result.elapsed_ms !== null && <span>{(result.elapsed_ms / 1000).toLocaleString("vi-VN", { maximumFractionDigits: 1 })} s</span>}
          {result.truncated && <span className=
            "warning">Model dừng ở giới hạn token; khối cuối chưa hoàn chỉnh đã bị bỏ.</span>}
          <span className="infer-canvas-spacer" />
          <Tooltip title="Chạy lại ảnh này với cùng endpoint và prompt"><Button size="small" type="text" icon={
            <RedoOutlined />} onClick={() => { void retry(); }}>Chạy lại</Button></Tooltip>
        </div>}
      </div>

      <div className="infer-resizer" role="separator" aria-orientation="vertical" aria-label="Kéo để đổi độ rộng"
        onPointerDown={startResize} />

      <aside className="infer-side infer-inspector" aria-label="Các khối nhận diện">
        {current && <div className="infer-inspector-head">
          <div className="infer-inspector-title">
            <strong>Khối · {regions.length}</strong>
            <Tag color={REVIEW[status][1]} data-testid="infer-review-status">{REVIEW[status][0]}</Tag>
            {status === "verified" && <small>{current.saved ? "Đã lưu vào dataset" : "Đang lưu vào dataset…"}</small>}
            {draft && <small className="warning">Chưa lưu</small>}
          </div>
          <div className="infer-inspector-actions">
            {draft && <Tooltip title="Ctrl+S"><Button icon={<SaveOutlined />} data-testid="infer-save" loading={
              saving} onClick={() => { void saveDraft(); }}>Lưu</Button></Tooltip>}
            {(draft || result?.edited) && <Tooltip title="Bỏ mọi chỉnh sửa, dùng lại kết quả model"><Button icon={
              <RollbackOutlined />}
            data-testid="infer-revert" onClick={() => (draft && !result?.edited ? setDraft(null) : revert())}
            >Khôi phục</Button></Tooltip>}
            {status === "verified" && !draft ?
              <Button icon={<UndoOutlined />} data-testid="infer-unverify" loading={saving}
                onClick={() => { void review({ review_status: result?.edited ? "edited" : "new" }); }}
              >Bỏ duyệt</Button> :
              <Tooltip title="Lưu ảnh này vào dataset như một mẫu đã gán nhãn, rồi sang file tiếp theo (C)">
                <Button type="primary" icon={<CheckOutlined />} data-testid="infer-verify" loading={saving}
                  disabled={!editable}
                  onClick={() => { void verify(); }}>Duyệt</Button></Tooltip>}
            <Tooltip title="Xoá ảnh khỏi lần chạy và khỏi dataset"><Button danger icon={<DeleteOutlined />}
              aria-label="Xoá ảnh" data-testid="infer-remove"
              onClick={() => remove([current], current.original_name)} /></Tooltip>
          </div>
          {actionError && <Alert type="error" showIcon message={actionError} />}
        </div>}
        {result?.status === "done" ? <>
          <InferBlocks regions={regions} selection={selection} onSelect={select("list")} editable={editable}
            onChange={setDraft} />
          {result.raw_text && <details className="infer-raw"><summary>Kết quả thô của model</summary><pre>{
            result.raw_text}</pre></details>}
        </> : current && <p className="infer-blocks-empty">{item.isPending ? "Đang tải…" :
          "Chưa có kết quả cho ảnh này."}</p>}
      </aside>
    </div>}

    <Drawer rootClassName="dataset-hub-page" title="Lần chạy mới" width="min(720px, 100vw)" open={creating} onClose=
      {() => setCreating(false)}
    styles={{ mask: { backgroundColor: "rgba(15, 23, 42, 0.42)" } }}>
      <div className="infer-new-run">
        <p className="training-hint">Dataset: <strong>{datasetName ?? (datasetId || "chưa chọn")}
        </strong>. Kết quả chờ bạn duyệt; chỉ ảnh đã duyệt được lưu vào dataset làm mẫu có nhãn.</p>
        {config}
        {blocker && <Alert type="info" showIcon message={blocker} />}
        <div className="infer-new-run-actions">
          <Button type="primary" icon={<PlayCircleOutlined />} data-testid="infer-batch-start" loading={start.isPending}
            disabled={!!blocker || !!progress} onClick={() => start.mutate()}>Chạy toàn bộ ảnh của dataset</Button>
        </div>
        {start.error && <Alert type="error" showIcon message={start.error.message} />}
        <div className="infer-image-field"><span>Hoặc thêm file vào dataset rồi chỉ chạy các file này <span
          className="infer-field-optional">Ảnh hoặc PDF</span></span>
        <label className="infer-upload" htmlFor="infer-batch-files"><UploadOutlined aria-hidden="true" />
          <span><strong>{files.length ? `${files.length} file: ${files.map((file) => file.name).join(", ")}` :
            "Chọn ảnh hoặc PDF"}</strong>
          <small>Ảnh mới và các trang PDF được thêm vào bản đang làm của dataset, như khi cập nhật dataset.</small>
          </span>
          <input id="infer-batch-files" data-testid="infer-batch-files" type="file" multiple accept=
            "image/*,application/pdf,.pdf" disabled={!!progress}
          onChange={(event) => { setFiles([...(event.target.files ?? [])]); setUploadError(""); }} />
        </label>
        <label className="infer-dpi" htmlFor="infer-batch-dpi">DPI khi tách trang PDF
          <InputNumber id="infer-batch-dpi" data-testid="infer-batch-dpi" size="small" min={72} max={600} step={
            50} value={dpi} disabled={!!progress}
          onChange={(value) => { if (value) setDpi(value); }} />
          <small>Ảnh gửi nguyên bản; chỉ PDF được render theo DPI này.</small>
        </label></div>
        <div className="infer-new-run-actions">
          <Button icon={<CloudUploadOutlined />} data-testid="infer-batch-upload" loading={!!progress} disabled={
            !!blocker || !files.length || start.isPending}
          onClick={() => { void addAndRun(); }}>Thêm file và chạy</Button>
          {progress && <span className="training-hint" role="status">{progress}</span>}
        </div>
        {uploadError && <Alert type="error" showIcon data-testid="infer-batch-upload-error" message={uploadError} />}
      </div>
    </Drawer>
  </section>;
}
