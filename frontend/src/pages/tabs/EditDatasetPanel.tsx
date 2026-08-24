import { useState } from "react";
import { ApiError, updateDataset } from "../../api/client";
import type { DatasetResponse, DatasetStatus, DatasetUpdateRequest, Gated, Visibility } from "../../api/types";
import { DATASET_STATUS, LANGUAGES, LICENSES, toggle } from "../../vocab";
import { Icon } from "../../components/hf/icons";

/**
 * Sửa lại đúng những field đã khai lúc tạo dataset (NewDatasetPage bước 1) —
 * không đụng task/ảnh/nhãn, những cái đó có luồng riêng vì chúng ghi ra
 * blobs/annotation_sets chứ không phải bảng `datasets`.
 *
 * slug KHÔNG có mặt ở đây: backend cấm sửa nó qua PATCH (extra="forbid") vì
 * nó là định danh trong URL, đổi sẽ phá link cũ.
 */
export default function EditDatasetPanel({
  dataset,
  onSaved,
  onCancel,
}: {
  dataset: DatasetResponse;
  onSaved: (next: DatasetResponse) => void;
  onCancel: () => void;
}) {
  const [prettyName, setPrettyName] = useState(dataset.pretty_name);
  const [description, setDescription] = useState(dataset.description);
  const [license, setLicense] = useState(dataset.license ?? "internal");
  const [status, setStatus] = useState<DatasetStatus>(dataset.status);
  const [visibility, setVisibility] = useState<Visibility>(dataset.visibility);
  const [gated, setGated] = useState<Gated>(dataset.gated);
  const [languages, setLanguages] = useState<string[]>(dataset.languages);
  const [tagInput, setTagInput] = useState(dataset.tags.join(", "));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const valid = prettyName.trim() !== "";

  async function handleSave() {
    setBusy(true);
    setError(null);
    try {
      const tags = tagInput
        .split(",")
        .map((tag) => tag.trim())
        .filter(Boolean);
      // Chỉ field thật sự đổi mới gửi lên — không phải để tối ưu payload, mà
      // vì backend dùng exclude_unset: field VẮNG MẶT nghĩa là "giữ nguyên",
      // còn gửi `null` (với license/card_markdown/metadata) nghĩa là "xoá".
      // Gửi mọi field kể cả không đổi vẫn đúng ngữ nghĩa, chỉ là thừa việc so
      // sánh phía server — giữ vậy cho đơn giản và không có rủi ro xoá nhầm.
      const body: DatasetUpdateRequest = {
        pretty_name: prettyName.trim(),
        description,
        license,
        status,
        visibility,
        gated,
        languages,
        tags,
      };
      onSaved(await updateDataset(dataset.dataset_id, body));
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="wizard-panel edit-dataset-panel">
      <h2>Sửa thông tin dataset</h2>
      <p className="empty-hint">
        Slug (<code>{dataset.slug}</code>) không sửa được ở đây vì nó là định danh trong
        đường dẫn — đổi sẽ làm hỏng mọi liên kết cũ tới bộ dữ liệu này.
      </p>

      {error && <div className="note error">{error}</div>}

      <div className="form-grid">
        <label>
          <span>Tên hiển thị *</span>
          <input value={prettyName} onChange={(event) => setPrettyName(event.target.value)} />
        </label>
        <label>
          <span>Owner</span>
          <input value={dataset.owner} disabled title="Chuyển quyền sở hữu chỉ admin mới làm được" />
        </label>
        <label>
          <span>License</span>
          <select value={license} onChange={(event) => setLicense(event.target.value)}>
            {LICENSES.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>Vòng đời</span>
          <select value={status} onChange={(event) => setStatus(event.target.value as DatasetStatus)}>
            {DATASET_STATUS.map((item) => (
              <option key={item.key} value={item.key}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>Phạm vi</span>
          <select value={visibility} onChange={(event) => setVisibility(event.target.value as Visibility)}>
            <option value="private">private</option>
            <option value="internal">internal</option>
            <option value="public">public</option>
          </select>
        </label>
        <label>
          <span>Gated</span>
          <select value={gated} onChange={(event) => setGated(event.target.value as Gated)}>
            <option value="none">none</option>
            <option value="auto">auto</option>
            <option value="manual">manual</option>
          </select>
        </label>
        <label className="span-2">
          <span>Mô tả</span>
          <textarea
            rows={3}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </label>
        <label className="span-2">
          <span>Tags (phân tách bằng dấu phẩy)</span>
          <input value={tagInput} onChange={(event) => setTagInput(event.target.value)} />
        </label>
      </div>

      <h3>Ngôn ngữ</h3>
      <div className="task-grid">
        {LANGUAGES.map((item) => (
          <button
            type="button"
            key={item.key}
            className={`pill ${languages.includes(item.key) ? "selected" : ""}`}
            onClick={() => setLanguages(toggle(languages, item.key))}
          >
            <Icon name="globe" color="#60a5fa" />
            {item.label}
          </button>
        ))}
      </div>

      <p className="empty-hint">
        Task/nhãn không sửa ở đây — chúng gắn với ảnh và annotation set thật, không phải
        metadata mô tả. Thêm nhãn mới ở tab "Nhãn dữ liệu".
      </p>

      <div className="wizard-actions">
        <button type="button" className="btn" onClick={onCancel} disabled={busy}>
          Huỷ
        </button>
        <button type="button" className="btn primary" onClick={handleSave} disabled={busy || !valid}>
          {busy ? "Đang lưu…" : "Lưu thay đổi"}
        </button>
      </div>
    </div>
  );
}
