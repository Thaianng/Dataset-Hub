import { useState } from "react";
import { ApiError, restoreVersion } from "../../api/client";
import { Icon } from "../../components/hf/icons";

export default function RestoreVersionDialog({
  datasetId,
  sourceVersion,
  onClose,
  onRestored,
}: {
  datasetId: string;
  sourceVersion: string;
  onClose: () => void;
  onRestored: (datasetVersion: string) => void;
}) {
  const [datasetVersion, setDatasetVersion] = useState(`${sourceVersion}-restored`);
  const [createdBy, setCreatedBy] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = datasetVersion.trim() !== "" && createdBy.trim() !== "";

  async function handleSubmit() {
    if (!valid) return;
    setBusy(true);
    setError(null);
    try {
      const restored = await restoreVersion(datasetId, sourceVersion, {
        dataset_version: datasetVersion.trim(),
        created_by: createdBy.trim(),
      });
      onRestored(restored.dataset_version);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      setBusy(false);
    }
  }

  return (
    <div className="modal-overlay" role="presentation" onClick={busy ? undefined : onClose}>
      <div
        className="modal-panel freeze-version-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="restore-version-title"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="freeze-dialog-header">
          <span><Icon name="stack" /></span>
          <div>
            <small>Iceberg time travel</small>
            <h2 id="restore-version-title">Khôi phục snapshot</h2>
          </div>
          <button type="button" className="freeze-dialog-close" onClick={onClose} disabled={busy} aria-label="Đóng">×</button>
        </header>
        <div className="freeze-dialog-body">
          <p className="freeze-dialog-description">
            Tái tạo toàn bộ ảnh, split và liên kết nhãn của <b>{sourceVersion}</b> thành một version mới.
            Snapshot nguồn vẫn giữ nguyên và lịch sử không bị viết lại.
          </p>
          {error && <div className="note error">{error}</div>}
          <label>
            <span>Tên version mới *</span>
            <input autoFocus value={datasetVersion} onChange={(event) => setDatasetVersion(event.target.value)} disabled={busy} />
          </label>
          <label>
            <span>Người thực hiện *</span>
            <input value={createdBy} onChange={(event) => setCreatedBy(event.target.value)} placeholder="tên hoặc email" disabled={busy} />
          </label>
          <div className="restore-source-summary">
            <span>Snapshot nguồn</span>
            <strong>{sourceVersion}</strong>
            <small>Ảnh, split và annotation set IDs được đọc trực tiếp bằng Iceberg snapshot ID.</small>
          </div>
        </div>
        <footer className="freeze-dialog-actions">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>Huỷ</button>
          <button type="button" className="btn primary" onClick={handleSubmit} disabled={!valid || busy}>
            {busy ? "Đang khôi phục…" : "Khôi phục thành version mới"}
          </button>
        </footer>
      </div>
    </div>
  );
}
