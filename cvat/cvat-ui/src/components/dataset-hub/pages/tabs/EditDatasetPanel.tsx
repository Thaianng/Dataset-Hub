import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import SyntheticToggle from "../../components/SyntheticToggle";
import { ApiError, listPiiScanRuns, updateDataset } from "../../api/client";
import { useToast } from "../../components/ui/toast";
import type {
  DatasetResponse, DatasetStatus, DatasetUpdateRequest, Gated, PiiScanRunResponse, Visibility,
} from "../../api/types";
import {
  DATASET_STATUS, GATED, GATED_BY_KEY, LANGUAGES, LICENSES, toggle,
} from "../../vocab";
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
      .catch((requestError) => setError(requestError instanceof ApiError ?
        `${requestError.status}: ${requestError.message}` : String(requestError)));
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
      toast.success(translate("Đã lưu thay đổi"));
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="edit-dataset-panel" data-testid="dataset-edit-form" aria-busy={busy} onSubmit={(event) => {
      event.preventDefault(); void handleSave();
    }}>
      <header className="metadata-edit-hero">
        <span className="metadata-edit-hero-icon"><Icon name="table" /></span>
        <div>
          <h2>{translate("Sửa thông tin dataset")}</h2>
        </div>
        <button type="button" className="btn metadata-edit-close" onClick={onCancel} disabled={busy}>{translate("Huỷ chỉnh sửa")}</button>
      </header>

      <div className="metadata-edit-identity">
        <Icon name="lock" />
        <div>
          <strong>{translate("Định danh được giữ cố định")}</strong>
          <span>{`${translate("Slug")} `}<code>{dataset.slug}</code>{` ${translate("không thể sửa để các liên kết cũ luôn hoạt động.")}`}</span>
        </div>
      </div>

      {error && <div className="note error" role="alert" data-testid="dataset-edit-error">{error}</div>}

      <fieldset className="metadata-edit-content" disabled={busy}>
        <section className="metadata-edit-section">
          <div className="metadata-edit-section-heading">
            <div><h3>{translate("Thông tin cơ bản")}</h3></div>
          </div>
          <div className="metadata-edit-form-grid">
            <label>
              <span>{`${translate("Tên hiển thị")} `}<b>*</b></span>
              <input data-testid="dataset-edit-name" required maxLength={256} value={prettyName} onChange={
                (event) => setPrettyName(event.target.value)} />
            </label>
            <label>
              <span>{translate("Chủ sở hữu")}</span>
              <input value={dataset.owner} disabled title={translate("Chuyển quyền sở hữu chỉ admin mới làm được")} />
            </label>
            <label className="span-2">
              <span>{translate("Mô tả")}</span>
              <textarea
                rows={4}
                maxLength={4096}
                data-testid="dataset-edit-description"
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                placeholder={translate("Mô tả nội dung, mục đích và phạm vi sử dụng dataset")}
              />
            </label>
          </div>
        </section>

        <section className="metadata-edit-section" aria-labelledby="metadata-tasks-heading">
          <div className="metadata-edit-section-heading">
            <div><h3 id=
              "metadata-tasks-heading">{translate("Bài toán AI")}</h3></div>
          </div>
          <DatasetTaskPicker selected={selectedTasks} onChange={setSelectedTasks} disabled={busy} />
        </section>

        <section className="metadata-edit-section">
          <div className="metadata-edit-section-heading">
            <div><h3>{translate("Quản trị và truy cập")}</h3></div>
          </div>
          <div className="metadata-edit-form-grid metadata-edit-governance-grid">
            <label>
              <span>{translate("Giấy phép")}</span>
              <select value={license} onChange={(event) => setLicense(event.target.value)}>
                {LICENSES.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            </label>
            <label>
              <span>{translate("Vòng đời")}</span>
              <select value={status} onChange={(event) => setStatus(event.target.value as DatasetStatus)}>
                {DATASET_STATUS.filter((item) => item.key !== "published" ||
                   dataset.status === "published").map((item) => (
                  <option
                    key={item.key}
                    value={item.key}
                    disabled={item.key === "published"}
                  >
                    {item.label}
                    {item.key === "published" ? ` ${translate("(trạng thái cũ)")}` : ""}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>{translate("Phân loại dữ liệu")}</span>
              <select value={visibility} onChange={(event) => setVisibility(event.target.value as Visibility)}>
                <option value="public">{translate("Public — được phép công khai")}</option>
                <option value="internal">{translate("Internal — chỉ dùng nội bộ")}</option>
                <option value="private">{translate("Private — chỉ chủ sở hữu và người được chia sẻ")}</option>
                <option value="restricted">{translate("Restricted — dữ liệu nhạy cảm, truy cập hạn chế")}</option>
                <option value="confidential">{translate("Confidential — dữ liệu mật, kiểm soát nghiêm ngặt")}</option>
              </select>
            </label>
            <label>
              <span>{translate("Kiểm soát truy cập")}</span>
              <select value={gated} onChange={(event) => setGated(event.target.value as Gated)}>
                {GATED.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
              </select>
              <small>{GATED_BY_KEY.get(gated)!.hint}</small>
            </label>
            <SyntheticToggle checked={isSynthetic} onChange={setIsSynthetic} testId="dataset-edit-synthetic" />
            <div className={`metadata-pii-evidence span-2${latestPiiRun?.n_flagged ? " flagged" : ""}`}>
              <span className="metadata-pii-evidence-icon"><Icon name="lock" /></span>
              <div>
                <small>{translate("Bằng chứng PII gần nhất")}</small>
                <strong>{latestPiiRun ?
                  formatMessage("{0} / {1} ảnh bị gắn cờ", [String(latestPiiRun.n_flagged.toLocaleString(intlLocale)), String(latestPiiRun.n_total.toLocaleString(intlLocale,
                  ))]) : translate("Dataset chưa được quét PII")}</strong>
                <p>{latestPiiRun && latestPiiRun.n_total !== dataset.n_assets ?
                  formatMessage("Kết quả đã cũ: scan bao phủ {0} ảnh, dataset hiện có {1} ảnh.", [String(latestPiiRun.n_total.toLocaleString(intlLocale,
                  )), String(dataset.n_assets.toLocaleString(intlLocale))]) : latestPiiRun?.n_flagged ?
                    translate("Kết quả model cho thấy dataset có dữ liệu cần review và hạn chế quyền truy cập.") :
                    latestPiiRun ? translate("Không phát hiện PII trong phạm vi lần quét gần nhất.") :
                      translate("Chạy PII scan trong Metadata trước khi phát hành dataset.")}</p>
              </div>
              {latestPiiRun && latestPiiRun.n_flagged > 0 && visibility !== "restricted" &&
                 visibility !== "confidential" && <button type="button" onClick={() => setVisibility("restricted")}
              >{translate("Áp dụng Restricted")}</button>}
            </div>
          </div>
        </section>

        <section className="metadata-edit-section">
          <div className="metadata-edit-section-heading">
            <div><h3>{translate("Phân loại")}</h3></div>
          </div>
          <div className="metadata-edit-form-grid">
            <label className="span-2">
              <span>{translate("Tags")}</span>
              <input
                value={tagInput}
                onChange={(event) => setTagInput(event.target.value)}
                placeholder="ocr, documents, vietnamese"
              />
              <small>{translate("Phân tách các tag bằng dấu phẩy.")}</small>
            </label>
            <div className="metadata-language-field span-2">
              <span>{translate("Ngôn ngữ")}</span>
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

        <div className="metadata-edit-actions">
          <span>{!valid && translate("Tên hiển thị không được để trống")}</span>
          <div>
            <button type="button" className="btn" onClick={onCancel} disabled={busy}>{translate("Huỷ")}</button>
            <button type="submit" className="btn primary" data-testid="dataset-edit-save" disabled={busy || !valid}>
              {busy ? translate("Đang lưu…") : translate("Lưu thay đổi")}
            </button>
          </div>
        </div>
      </fieldset>
    </form>
  );
}
