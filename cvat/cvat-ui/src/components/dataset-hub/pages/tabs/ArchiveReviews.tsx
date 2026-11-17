import { formatMessage, translate } from "i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  Alert, Button, Card, Input, Modal, Select, Space, Table, Tag,
} from "antd";
import {
  FolderOpenOutlined, FileOutlined, UploadOutlined, ArrowLeftOutlined,
} from "@ant-design/icons";
import { useCurrentUser } from "../../api/useCurrentUser";
import { archiveReviewRequest, registerSource } from "../../api/client";
import "./archive-reviews.css";

interface Review { review_id: string; filename: string; status: string; error: string | null; total_files: number |
   null; duplicate_files: number }
interface Entry { path: string; directory: boolean; files: number; size_bytes: number; role: string }
interface FolderPage { items: Entry[]; next_offset: number | null; data_count: number; label_count: number;
  ignored_count: number; total_count: number }
interface Preview { kind: string; url?: string; text?: string; truncated?: boolean }
const STATES: Record<string, string> = {
  queued: translate("Chờ giải nén"),
  extracting: translate("Đang giải nén và lưu file"),
  review: translate("Chọn dữ liệu"),
  importing: translate("Đang nhập"),
  done: translate("Đã nhập"),
  failed: translate("Cần kiểm tra"),
};
const ROLES = [{ value: "ignore", label: <span data-testid="archive-option-ignore">{translate("Bỏ qua")}</span> }, {
  value: "data",
  label: <span data-testid="archive-option-data">{translate("Dữ liệu")}</span>,
}, {
  value: "label",
  label: <span data-testid=
    "archive-option-label">{translate("Nhãn")}</span>,
}];

export default function ArchiveReviews({ datasetId, onSourceCreated }: { datasetId: string; onSourceCreated: () =>
void }): JSX.Element {
  const [selected, setSelected] = useState<string | null>(null);
  const [directory, setDirectory] = useState("");
  const [offset, setOffset] = useState(0);
  const [actionError, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [url, setUrl] = useState("");
  const [format, setFormat] = useState("auto");
  const [task, setTask] = useState("object-detection");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewName, setPreviewName] = useState("");
  const user = useCurrentUser();
  const client = useQueryClient();
  const scope = ["dataset", user?.user_id, datasetId, "archive-reviews"];
  const reviewsQuery = useQuery({
    queryKey: scope,
    queryFn: ({ signal }) => archiveReviewRequest<Review[]>(datasetId, "", { signal }),
    refetchInterval: (query) => (query.state.data?.some((review) => ["queued", "extracting",
      "importing"].includes(review.status)) ? 5000 : 30_000),
  });
  const reviews = reviewsQuery.data ?? [];
  const active = reviews.find((review) => review.review_id === selected);
  const folderQuery = useQuery({
    queryKey: [...scope, selected, directory, offset],
    queryFn: ({ signal }) => archiveReviewRequest<FolderPage>(datasetId,
      `/${selected}/entries?directory=${encodeURIComponent(directory)}&offset=${offset}`,
      { signal }),
    enabled: selected !== null && !busy,
    refetchInterval: active?.status === "extracting" ? 5000 : false,
  });
  const page = folderQuery.data;
  const error = actionError ?? reviewsQuery.error?.message ?? folderQuery.error?.message;
  async function action(run: () => Promise<object | void>): Promise<void> {
    setBusy(true); setError(null);
    try {
      await client.cancelQueries({ queryKey: scope });
      await run();
      await client.invalidateQueries({ queryKey: ["dataset", user?.user_id, datasetId] });
    } catch (reason) { setError(String(reason)); } finally { setBusy(false); }
  }
  function assign(path: string, isDirectory: boolean, role: string): void {
    void action(() => archiveReviewRequest(datasetId, `/${selected}/selection`, {
      method: "PATCH",
      body: JSON.stringify({
        paths: isDirectory ? [] : [path], directory: isDirectory ? path : null, role,
      }),
    }));
  }
  async function openPreview(path: string): Promise<void> {
    setBusy(true); setError(null);
    try {
      const value = await archiveReviewRequest<Preview>(datasetId,
        `/${selected}/preview?path=${encodeURIComponent(path)}`,
        {});
      setPreview(value); setPreviewName(path);
    } catch (reason) { setError(String(reason)); } finally { setBusy(false); }
  }
  return <div className="hub-archive-reviews">
    <Card size="small" title={translate("Tải gói dữ liệu từ URL")}>
      <Space.Compact className="hub-archive-url">
        <Input value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://…/dataset.zip"
          aria-label={translate("URL gói dữ liệu")} data-testid="archive-url" />
        <Button icon={<UploadOutlined />} loading={busy} disabled={!url.trim()} data-testid="archive-download"
          onClick={() => {
            void action(async () => {
              await registerSource(datasetId, {
                kind: "http", uri: url.trim(), source_system: "url-review", created_by: "web", auto_start: true,
              }); setUrl(""); onSourceCreated();
            });
          }}>{translate("Tải về để chọn")}</Button>
      </Space.Compact>
      <p>{translate("ZIP, TAR, TAR.GZ, TAR.ZST · Tải và giải nén trước. Chỉ nhập những file bạn chọn vào dataset.")}</p>
    </Card>
    {error && <Alert type="error" showIcon message={error} />}
    {reviews.map((review) => <Card key={review.review_id} size="small" className="hub-archive-card" title={
      <Space><FolderOpenOutlined />{review.filename}<Tag>{STATES[review.status]}</Tag></Space>}
    extra={<Button data-testid={`archive-review-open-${review.review_id}`} onClick={() => {
      setSelected(review.review_id); setFormat("auto"); setDirectory(""); setOffset(0);
    }}>{translate("Xem thư mục")}</Button>}>
      {review.duplicate_files > 0 && <Alert type="info" showIcon message={
        formatMessage("Đã gộp {0} mục trùng tên và cùng nội dung.", [String(review.duplicate_files)])} />}
      {review.error && <Alert type="error" message={review.error} action={<Button onClick={() => {
        void action(() => archiveReviewRequest(datasetId, `/${review.review_id}/retry`, { method: "POST" }));
      }}
      >{translate("Thử lại / sửa lựa chọn")}</Button>} />}
      {selected === review.review_id && <>
        <Space wrap className="hub-archive-toolbar"><Button icon={<ArrowLeftOutlined />} disabled={!directory}
          onClick={() => { setDirectory(directory.split("/").slice(0, -1).join("/")); setOffset(0); }}
        >{translate("Lên thư mục")}</Button>
        <strong data-testid="archive-directory">/{directory}</strong>
        <Select aria-label={translate("Vai trò cả thư mục")} placeholder={translate("Chọn cả thư mục…")} disabled={busy ||
             review.status !== "review"} options={ROLES} onChange={(role) => assign(directory, true, role)} value={
          null} style={{ minWidth: 180 }} />
        </Space>
        {page && <Space wrap><Tag>{review.status === "extracting" ? formatMessage("{0} / {1} file đã lưu", [String(page.total_count), String(review.total_files ??
           "…")]) : `${page.total_count} file`}</Tag><Tag color="blue">{
          page.data_count}{` ${translate("dữ liệu")}`}</Tag><Tag color="gold">{page.label_count}{` ${translate("nhãn")}`}</Tag><Tag>{
          page.ignored_count}{` ${translate("bỏ qua")}`}</Tag></Space>}
        <Table<Entry> size="small" rowKey="path" dataSource={page?.items ?? []} loading={folderQuery.isPending &&
           !folderQuery.isError} pagination={false} columns={[
          {
            title: translate("Thư mục / File"),
            key: "path",
            render: (_, entry) => <Button type="link" data-testid={`archive-entry-${entry.path}`} icon={
              entry.directory ? <FolderOpenOutlined /> : <FileOutlined />} onClick={() => {
              if (entry.directory) { setDirectory(entry.path); setOffset(0); } else void openPreview(entry.path);
            }}>{entry.path.split("/").pop()}</Button>,
          },
          { title: translate("Số file"), dataIndex: "files", width: 80 },
          {
            title: translate("Dung lượng"),
            key: "size",
            width: 110,
            render: (_, entry) => `${(entry.size_bytes / 1024).toFixed(1)} KB`,
          },
          {
            title: translate("Sử dụng làm"),
            key: "role",
            width: 150,
            render: (_, entry) => <Select data-testid={
              `archive-role-${entry.path}`} aria-label={formatMessage("Vai trò {0}", [String(entry.path)])} value={entry.role === "mixed" ?
              null : entry.role} placeholder={translate("Nhiều lựa chọn")} disabled={busy || review.status !== "review"}
            options={ROLES} onChange={(role) => assign(entry.path, entry.directory, role)} style={{
              width:
               "100%",
            }} />,
          },
        ]} />
        <Space className="hub-archive-toolbar"><Button disabled={offset === 0} onClick={() => setOffset(Math.max(0,
          offset - 100))}>{translate("Trang trước")}</Button><Button disabled={page?.next_offset == null} onClick={() => setOffset(
          page!.next_offset!)}>{translate("Trang sau")}</Button></Space>
        {review.status === "review" && <Space wrap className="hub-archive-toolbar">
          <Select aria-label={translate("Định dạng nhãn")} data-testid="archive-label-format" value={format} onChange={setFormat}
            options={[{ value: "auto", label: translate("Tự nhận diện định dạng") }, { value: "coco", label: "COCO" }, {
              value:
               "yolo",
              label: translate("YOLO TXT · data.yaml"),
            }, {
              value: "custom",
              label: <span data-testid=
                "archive-option-custom">{translate("Custom · bbox 0–1000")}</span>,
            }]} />
          <Select aria-label={translate("Tác vụ nhãn")} value={task} onChange={setTask} options={[{
            value: "object-detection",
            label: translate("Object detection"),
          }, { value: "image-segmentation", label: translate("Segmentation") }]} />
          <Button type="primary" data-testid="archive-import" disabled={busy || !page?.data_count} loading={busy}
            onClick={() => {
              void action(() => archiveReviewRequest(datasetId, `/${selected}/import`, {
                method:
             "POST",
                body: JSON.stringify({ task, label_format: format }),
              }));
            }}>{translate("Nhập phần đã chọn")}</Button>
        </Space>}
      </>}
    </Card>)}
    <Modal open={preview !== null} getContainer={false} title={previewName} footer={null}
      onCancel={() => setPreview(null)} width={900}>
      {preview?.kind === "image" ? <img src={preview.url} alt={previewName} className=
        "hub-archive-preview-image" /> : <pre className="hub-archive-preview-text">{preview?.text}</pre>}
      {preview?.truncated && <p>{translate("Đang xem 64 KB đầu của file.")}</p>}
    </Modal>
  </div>;
}
