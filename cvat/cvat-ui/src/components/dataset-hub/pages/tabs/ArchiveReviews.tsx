import { useEffect, useState } from "react";
import { Alert, Button, Card, Input, Modal, Select, Space, Table, Tag } from "antd";
import { FolderOpenOutlined, FileOutlined, UploadOutlined, ArrowLeftOutlined } from "@ant-design/icons";
import { archiveReviewRequest, registerSource } from "../../api/client";
import "./archive-reviews.css";

interface Review { review_id: string; filename: string; status: string; error: string | null; total_files: number | null; duplicate_files: number }
interface Entry { path: string; directory: boolean; files: number; size_bytes: number; role: string }
interface FolderPage { items: Entry[]; next_offset: number | null; data_count: number; label_count: number; ignored_count: number; total_count: number }
interface Preview { kind: string; url?: string; text?: string; truncated?: boolean }
const STATES: Record<string, string> = { queued: "Chờ giải nén", extracting: "Đang giải nén và lưu file", review: "Chọn dữ liệu", importing: "Đang nhập", done: "Đã nhập", failed: "Cần kiểm tra" };
const ROLES = [{ value: "ignore", label: <span data-testid="archive-option-ignore">Bỏ qua</span> }, { value: "data", label: <span data-testid="archive-option-data">Dữ liệu</span> }, { value: "label", label: <span data-testid="archive-option-label">Nhãn</span> }];

export default function ArchiveReviews({ datasetId, onSourceCreated }: { datasetId: string; onSourceCreated: () => void }): JSX.Element {
  const [reviews, setReviews] = useState<Review[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [directory, setDirectory] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<FolderPage | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [url, setUrl] = useState("");
  const [format, setFormat] = useState("auto");
  const [task, setTask] = useState("object-detection");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewName, setPreviewName] = useState("");
  const active = reviews.find((review) => review.review_id === selected);
  useEffect(() => {
    let live = true;
    async function poll(): Promise<void> {
      try {
        const rows = await archiveReviewRequest<Review[]>(datasetId, "", {});
        if (live) setReviews(rows);
      } catch (reason) { if (live) setError(String(reason)); }
    }
    void poll();
    const timer = window.setInterval(() => void poll(), 5000);
    return () => { live = false; window.clearInterval(timer); };
  }, [datasetId, refresh]);
  useEffect(() => {
    const controller = new AbortController();
    setPage(null);
    async function loadFolder(): Promise<void> {
      if (!selected) return;
      try {
        const value = await archiveReviewRequest<FolderPage>(datasetId, `/${selected}/entries?directory=${encodeURIComponent(directory)}&offset=${offset}`, { signal: controller.signal });
        if (!controller.signal.aborted) setPage(value);
      } catch (reason) { if (!controller.signal.aborted) setError(String(reason)); }
    }
    void loadFolder();
    const timer = active?.status === "extracting" ? window.setInterval(() => void loadFolder(), 5000) : null;
    return () => { controller.abort(); if (timer !== null) window.clearInterval(timer); };
  }, [datasetId, selected, directory, offset, refresh, active?.status]);
  async function action(run: () => Promise<object | void>): Promise<void> {
    setBusy(true); setError(null);
    try { await run(); setRefresh((value) => value + 1); }
    catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }
  function assign(path: string, isDirectory: boolean, role: string): void {
    void action(() => archiveReviewRequest(datasetId, `/${selected}/selection`, { method: "PATCH", body: JSON.stringify({
      paths: isDirectory ? [] : [path], directory: isDirectory ? path : null, role,
    }) }));
  }
  return <div className="hub-archive-reviews">
    <Card size="small" title="Tải gói dữ liệu từ URL">
      <Space.Compact className="hub-archive-url">
        <Input value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://…/dataset.zip" aria-label="URL gói dữ liệu" data-testid="archive-url" />
        <Button icon={<UploadOutlined />} loading={busy} disabled={!url.trim()} data-testid="archive-download" onClick={() => void action(async () => {
          await registerSource(datasetId, { kind: "http", uri: url.trim(), source_system: "url-review", created_by: "web", auto_start: true }); setUrl(""); onSourceCreated();
        })}>Tải về để chọn</Button>
      </Space.Compact>
      <p>ZIP, TAR, TAR.GZ, TAR.ZST · Tải và giải nén trước. Chỉ nhập những file bạn chọn vào dataset.</p>
    </Card>
    {error && <Alert type="error" showIcon message={error} />}
    {reviews.map((review) => <Card key={review.review_id} size="small" className="hub-archive-card" title={<Space><FolderOpenOutlined />{review.filename}<Tag>{STATES[review.status]}</Tag></Space>}
      extra={<Button data-testid={`archive-review-open-${review.review_id}`} onClick={() => { setSelected(review.review_id); setFormat("auto"); setDirectory(""); setOffset(0); }}>Xem thư mục</Button>}>
      {review.duplicate_files > 0 && <Alert type="info" showIcon message={`Đã gộp ${review.duplicate_files} mục trùng tên và cùng nội dung.`} />}
      {review.error && <Alert type="error" message={review.error} action={<Button onClick={() => void action(() => archiveReviewRequest(datasetId, `/${review.review_id}/retry`, { method: "POST" }))}>Thử lại / sửa lựa chọn</Button>} />}
      {selected === review.review_id && <>
        <Space wrap className="hub-archive-toolbar"><Button icon={<ArrowLeftOutlined />} disabled={!directory} onClick={() => { setDirectory(directory.split("/").slice(0, -1).join("/")); setOffset(0); }}>Lên thư mục</Button>
          <strong data-testid="archive-directory">/{directory}</strong>
          <Select aria-label="Vai trò cả thư mục" placeholder="Chọn cả thư mục…" disabled={busy || review.status !== "review"} options={ROLES} onChange={(role) => assign(directory, true, role)} value={null} style={{ minWidth: 180 }} />
        </Space>
        {page && <Space wrap><Tag>{review.status === "extracting" ? `${page.total_count} / ${review.total_files ?? "…"} file đã lưu` : `${page.total_count} file`}</Tag><Tag color="blue">{page.data_count} dữ liệu</Tag><Tag color="gold">{page.label_count} nhãn</Tag><Tag>{page.ignored_count} bỏ qua</Tag></Space>}
        <Table<Entry> size="small" rowKey="path" dataSource={page?.items ?? []} loading={!page} pagination={false} columns={[
          { title: "Thư mục / File", key: "path", render: (_, entry) => <Button type="link" data-testid={`archive-entry-${entry.path}`} icon={entry.directory ? <FolderOpenOutlined /> : <FileOutlined />} onClick={() => {
            if (entry.directory) { setDirectory(entry.path); setOffset(0); }
            else void action(async () => { const value = await archiveReviewRequest<Preview>(datasetId, `/${selected}/preview?path=${encodeURIComponent(entry.path)}`, {}); setPreview(value); setPreviewName(entry.path); });
          }}>{entry.path.split("/").pop()}</Button> },
          { title: "Số file", dataIndex: "files", width: 80 },
          { title: "Dung lượng", key: "size", width: 110, render: (_, entry) => `${(entry.size_bytes / 1024).toFixed(1)} KB` },
          { title: "Sử dụng làm", key: "role", width: 150, render: (_, entry) => <Select data-testid={`archive-role-${entry.path}`} aria-label={`Vai trò ${entry.path}`} value={entry.role === "mixed" ? null : entry.role} placeholder="Nhiều lựa chọn" disabled={busy || review.status !== "review"} options={ROLES} onChange={(role) => assign(entry.path, entry.directory, role)} style={{ width: "100%" }} /> },
        ]} />
        <Space className="hub-archive-toolbar"><Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 100))}>Trang trước</Button><Button disabled={page?.next_offset == null} onClick={() => setOffset(page!.next_offset!)}>Trang sau</Button></Space>
        {review.status === "review" && <Space wrap className="hub-archive-toolbar">
          <Select aria-label="Định dạng nhãn" data-testid="archive-label-format" value={format} onChange={setFormat} options={[{ value: "auto", label: "Tự nhận diện định dạng" }, { value: "coco", label: "COCO" }, { value: "yolo", label: "YOLO TXT · data.yaml" }, { value: "custom", label: <span data-testid="archive-option-custom">Custom · bbox 0–1000</span> }]} />
          <Select aria-label="Tác vụ nhãn" value={task} onChange={setTask} options={[{ value: "object-detection", label: "Object detection" }, { value: "image-segmentation", label: "Segmentation" }]} />
          <Button type="primary" data-testid="archive-import" disabled={busy || !page?.data_count} loading={busy} onClick={() => void action(() => archiveReviewRequest(datasetId, `/${selected}/import`, { method: "POST", body: JSON.stringify({ task, label_format: format }) }))}>Nhập phần đã chọn</Button>
        </Space>}
      </>}
    </Card>)}
    <Modal open={preview !== null} title={previewName} footer={null} onCancel={() => setPreview(null)} width={900}>
      {preview?.kind === "image" ? <img src={preview.url} alt={previewName} className="hub-archive-preview-image" /> : <pre className="hub-archive-preview-text">{preview?.text}</pre>}
      {preview?.truncated && <p>Đang xem 64 KB đầu của file.</p>}
    </Modal>
  </div>;
}
