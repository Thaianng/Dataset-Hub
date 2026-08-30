import { useState } from "react";
import { ApiError, restoreVersion } from "../../api/client";
import { useCurrentUser } from "../../api/useCurrentUser";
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
  // Xem FreezeVersionDialog: người thực hiện lấy từ API key đang dùng, không
  // gõ tay. Rỗng = chưa tải xong /v1/me nên chặn submit.
  const createdBy = useCurrentUser()?.display_name ?? "";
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
            <h2 id="restore-version-title">Tạo phiên bản mới từ snapshot</h2>
          </div>
          <button type="button" className="freeze-dialog-close" onClick={onClose} disabled={busy} aria-label="Đóng">×</button>
        </header>
        <div className="freeze-dialog-body">
          <p className="freeze-dialog-description">
            Sao chép toàn bộ ảnh, split và liên kết nhãn của <b>{sourceVersion}</b> thành một phiên
            bản mới. Snapshot nguồn vẫn giữ nguyên và trạng thái Live không bị ghi đè.
          </p>
          {error && <div className="note error">{error}</div>}
          <label>
            <span>Tên phiên bản mới *</span>
            <input autoFocus value={datasetVersion} onChange={(event) => setDatasetVersion(event.target.value)} disabled={busy} />
          </label>
          <label>
            <span>Người thực hiện</span>
            <input value={createdBy || "đang tải…"} readOnly disabled />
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
            {busy ? "Đang tạo…" : "Tạo phiên bản mới"}
          </button>
        </footer>
      </div>
    </div>
  );
}
