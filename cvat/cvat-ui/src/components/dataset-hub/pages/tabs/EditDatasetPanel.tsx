import { useEffect, useState } from "react";
import { ApiError, listPiiScanRuns, updateDataset } from "../../api/client";
import { useToast } from "../../components/ui/toast";
import type { DatasetResponse, DatasetStatus, DatasetUpdateRequest, Gated, PiiScanRunResponse, Visibility } from "../../api/types";
import { DATASET_STATUS, GATED, GATED_BY_KEY, LANGUAGES, LICENSES, toggle } from "../../vocab";
import { Icon } from "../../components/hf/icons";
import DatasetTaskPicker from "./DatasetTaskPicker";
import "./edit-dataset.css";

/** Edit dataset metadata and intended tasks while retaining its URL and annotations. */
export default function EditDatasetPanel({
  dataset,
  onSaved,
  onCancel,
}: {
  dataset: DatasetResponse;
  onSaved: (next: DatasetResponse) => void;
  onCancel: () => void;
}): JSX.Element {
  const [prettyName, setPrettyName] = useState(dataset.pretty_name);
  const [description, setDescription] = useState(dataset.description);
  const [license, setLicense] = useState(dataset.license ?? "internal");
  const [status, setStatus] = useState<DatasetStatus>(dataset.status);
  const [visibility, setVisibility] = useState<Visibility>(dataset.visibility);
  const [gated, setGated] = useState<Gated>(dataset.gated);
  const [isSynthetic, setIsSynthetic] = useState(dataset.is_synthetic);
  const [languages, setLanguages] = useState<string[]>(dataset.languages);
  const [tagInput, setTagInput] = useState(dataset.tags.join(", "));
  const [selectedTasks, setSelectedTasks] = useState<string[]>(dataset.task_categories);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();
  const [latestPiiRun, setLatestPiiRun] = useState<PiiScanRunResponse | null>(null);

  useEffect(() => {
    listPiiScanRuns(dataset.dataset_id)
      .then((runs) => setLatestPiiRun(runs.find((run) => run.status === "done") ?? null))
      .catch((requestError) => setError(requestError instanceof ApiError ? `${requestError.status}: ${requestError.message}` : String(requestError)));
  }, [dataset.dataset_id]);

  const valid = prettyName.trim() !== "";

  async function handleSave(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const tags = tagInput
        .split(",")
        .map((tag) => tag.trim())
        .filter(Boolean);
      // Omit fields managed elsewhere so their stored values are preserved.
      const body: DatasetUpdateRequest = {
        pretty_name: prettyName.trim(),
        description,
        license,
        status,
        visibility,
        gated,
        is_synthetic: isSynthetic,
        languages,
        tags,
        task_categories: selectedTasks,
      };
      onSaved(await updateDataset(dataset.dataset_id, body));
      toast.success("Đã lưu thay đổi");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="edit-dataset-panel" data-testid="dataset-edit-form" aria-busy={busy} onSubmit={(event) => { event.preventDefault(); void handleSave(); }}>
      <header className="metadata-edit-hero">
        <span className="metadata-edit-hero-icon"><Icon name="table" /></span>
        <div>
          <span>Thông tin dataset</span>
          <h2>Sửa thông tin dataset</h2>
          <p>Chọn bài toán AI, cập nhật mô tả và quyền truy cập.</p>
        </div>
        <button type="button" className="btn metadata-edit-close" onClick={onCancel} disabled={busy}>
          Huỷ chỉnh sửa
        </button>
      </header>

      <div className="metadata-edit-identity">
        <Icon name="lock" />
        <div>
          <strong>Định danh được giữ cố định</strong>
          <span>Slug <code>{dataset.slug}</code> không thể sửa để các liên kết cũ luôn hoạt động.</span>
        </div>
      </div>

      {error && <div className="note error" role="alert" data-testid="dataset-edit-error">{error}</div>}

      <fieldset className="metadata-edit-content" disabled={busy}>
        <section className="metadata-edit-section">
          <div className="metadata-edit-section-heading">
            <span>01</span>
            <div><h3>Thông tin cơ bản</h3><p>Tên và nội dung giúp mọi người nhận diện dataset.</p></div>
          </div>
          <div className="metadata-edit-form-grid">
            <label>
              <span>Tên hiển thị <b>*</b></span>
              <input data-testid="dataset-edit-name" required maxLength={256} value={prettyName} onChange={(event) => setPrettyName(event.target.value)} />
              <small>Tên được hiển thị trong danh sách và trang chi tiết.</small>
            </label>
            <label>
              <span>Chủ sở hữu</span>
              <input value={dataset.owner} disabled title="Chuyển quyền sở hữu chỉ admin mới làm được" />
              <small>Chỉ quản trị viên có thể chuyển quyền sở hữu.</small>
            </label>
            <label className="span-2">
              <span>Mô tả</span>
              <textarea
                rows={4}
                maxLength={4096}
                data-testid="dataset-edit-description"
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                placeholder="Mô tả nội dung, mục đích và phạm vi sử dụng dataset"
              />
            </label>
          </div>
        </section>

        <section className="metadata-edit-section" aria-labelledby="metadata-tasks-heading">
          <div className="metadata-edit-section-heading">
            <span>02</span>
            <div><h3 id="metadata-tasks-heading">Bài toán AI</h3><p>Chọn các bài toán dataset phục vụ. Dùng để tìm dataset qua bộ lọc Task.</p></div>
          </div>
          <DatasetTaskPicker selected={selectedTasks} onChange={setSelectedTasks} disabled={busy} />
        </section>

        <section className="metadata-edit-section">
          <div className="metadata-edit-section-heading">
            <span>03</span>
            <div><h3>Quản trị và truy cập</h3><p>Thiết lập vòng đời, phạm vi và chính sách truy cập.</p></div>
          </div>
          <div className="metadata-edit-form-grid metadata-edit-governance-grid">
            <label>
              <span>Giấy phép</span>
              <select value={license} onChange={(event) => setLicense(event.target.value)}>
                {LICENSES.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            </label>
            <label>
              <span>Vòng đời</span>
              <select value={status} onChange={(event) => setStatus(event.target.value as DatasetStatus)}>
                {DATASET_STATUS.filter((item) => item.key !== "published" || dataset.status === "published").map((item) => (
                  <option
                    key={item.key}
                    value={item.key}
                    disabled={item.key === "published"}
                  >
                    {item.label}
                    {item.key === "published" ? " (trạng thái cũ)" : ""}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>Phân loại dữ liệu</span>
              <select value={visibility} onChange={(event) => setVisibility(event.target.value as Visibility)}>
                <option value="public">Public — được phép công khai</option>
                <option value="internal">Internal — chỉ dùng nội bộ</option>
                <option value="private">Private — chỉ chủ sở hữu và người được chia sẻ</option>
                <option value="restricted">Restricted — dữ liệu nhạy cảm, truy cập hạn chế</option>
                <option value="confidential">Confidential — dữ liệu mật, kiểm soát nghiêm ngặt</option>
              </select>
              <small>Phân loại do người quản trị xác nhận; kết quả scan bên dưới là bằng chứng hỗ trợ.</small>
            </label>
            <label>
              <span>Kiểm soát truy cập</span>
              <select value={gated} onChange={(event) => setGated(event.target.value as Gated)}>
                {GATED.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
              </select>
              <small>{GATED_BY_KEY.get(gated)!.hint}</small>
            </label>
            <label className="metadata-synthetic-toggle span-2">
              <input
                type="checkbox"
                checked={isSynthetic}
                onChange={(event) => setIsSynthetic(event.target.checked)}
              />
              <span className="metadata-toggle-control" aria-hidden="true" />
              <span><strong>Dữ liệu tổng hợp</strong><small>Toàn bộ hoặc một phần dữ liệu do model sinh ra.</small></span>
            </label>
            <div className={`metadata-pii-evidence span-2${latestPiiRun?.n_flagged ? " flagged" : ""}`}>
              <span className="metadata-pii-evidence-icon"><Icon name="lock" /></span>
              <div>
                <small>Bằng chứng PII gần nhất</small>
                <strong>{latestPiiRun ? `${latestPiiRun.n_flagged.toLocaleString()} / ${latestPiiRun.n_total.toLocaleString()} ảnh bị gắn cờ` : "Dataset chưa được quét PII"}</strong>
                <p>{latestPiiRun && latestPiiRun.n_total !== dataset.n_assets ? `Kết quả đã cũ: scan bao phủ ${latestPiiRun.n_total.toLocaleString()} ảnh, dataset hiện có ${dataset.n_assets.toLocaleString()} ảnh.` : latestPiiRun?.n_flagged ? "Kết quả model cho thấy dataset có dữ liệu cần review và hạn chế quyền truy cập." : latestPiiRun ? "Không phát hiện PII trong phạm vi lần quét gần nhất." : "Chạy PII scan trong Metadata trước khi phát hành dataset."}</p>
              </div>
              {latestPiiRun && latestPiiRun.n_flagged > 0 && visibility !== "restricted" && visibility !== "confidential" && <button type="button" onClick={() => setVisibility("restricted")}>Áp dụng Restricted</button>}
            </div>
          </div>
        </section>

        <section className="metadata-edit-section">
          <div className="metadata-edit-section-heading">
            <span>04</span>
            <div><h3>Phân loại</h3><p>Thêm từ khoá và ngôn ngữ để dataset dễ tìm kiếm hơn.</p></div>
          </div>
          <div className="metadata-edit-form-grid">
            <label className="span-2">
              <span>Tags</span>
              <input
                value={tagInput}
                onChange={(event) => setTagInput(event.target.value)}
                placeholder="ocr, documents, vietnamese"
              />
              <small>Phân tách các tag bằng dấu phẩy.</small>
            </label>
            <div className="metadata-language-field span-2">
              <span>Ngôn ngữ</span>
              <div className="metadata-language-grid">
                {LANGUAGES.map((item) => (
                  <button
                    type="button"
                    key={item.key}
                    className={languages.includes(item.key) ? "selected" : ""}
                    onClick={() => setLanguages(toggle(languages, item.key))}
                    aria-pressed={languages.includes(item.key)}
                  >
                    <Icon name="globe" />
                    {item.label}
                    <span className="metadata-language-check"><Icon name="check" /></span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </section>

        <div className="metadata-edit-note">
          <Icon name="bbox" />
          <p><strong>Ảnh và nhãn không thay đổi tại đây.</strong> Quản lý dữ liệu và annotation trong các tab tương ứng.</p>
        </div>

        <div className="metadata-edit-actions">
          <span>{valid ? "Sẵn sàng lưu thay đổi" : "Tên hiển thị không được để trống"}</span>
          <div>
            <button type="button" className="btn" onClick={onCancel} disabled={busy}>Huỷ</button>
            <button type="submit" className="btn primary" data-testid="dataset-edit-save" disabled={busy || !valid}>
              {busy ? "Đang lưu…" : "Lưu thay đổi"}
            </button>
          </div>
        </div>
      </fieldset>
    </form>
  );
}
