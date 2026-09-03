import { useState } from "react";
import { ApiError, purgeDataset } from "../../api/client";
import type { DatasetResponse } from "../../api/types";

const CONFIRM_PHRASE = "DELETE ALL";

/**
 * Hoàn tất xoá một dataset ĐANG Ở TRASH — không hoàn tác được, cùng mức độ
 * nghiêm trọng với DeleteDatasetDialog nên giữ nguyên gõ xác nhận. Chỉ bấm
 * được khi đã qua delete_at — server tự kiểm lại (409 nếu chưa), nút disable
 * ở đây chỉ là UX, không phải lớp bảo vệ thật.
 */
export default function PurgeDatasetDialog({
  dataset,
  onPurged,
  onCancel,
}: {
  dataset: DatasetResponse;
  onPurged: () => void;
  onCancel: () => void;
}) {
  const [confirmText, setConfirmText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const overdue = dataset.delete_at !== null && new Date(dataset.delete_at) <= new Date();
  const canPurge = overdue && confirmText === CONFIRM_PHRASE;

  async function handlePurge() {
    setBusy(true);
    setError(null);
    try {
      await purgeDataset(dataset.dataset_id);
      onPurged();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      setBusy(false);
    }
  }

  return (
    <div className="modal-overlay" role="presentation" onClick={onCancel}>
      <div
        className="modal-panel danger-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="purge-dataset-title"
        onClick={(event) => event.stopPropagation()}
      >
        <h2 id="purge-dataset-title">Xoá vĩnh viễn "{dataset.pretty_name}"?</h2>
        <p className="empty-hint">
          Xoá hẳn khỏi Trash: toàn bộ project của dataset này trên Label Studio, bộ nhãn, alias
          ảnh, ingest source và version. Ảnh gốc trong kho (blobs) không còn dataset nào tham
          chiếu cũng sẽ bị xoá thật.{" "}
          <strong>Không thể hoàn tác.</strong>
        </p>

        {!overdue && dataset.delete_at && (
          <div className="note">
            Chưa hết hạn giữ 7 ngày (đến {new Date(dataset.delete_at).toLocaleString("vi-VN")}).
            Không thể xoá vĩnh viễn cho tới lúc đó — hãy khôi phục nếu muốn giữ lại, hoặc quay lại
            sau.
          </div>
        )}

        {error && <div className="note error">{error}</div>}

        <label>
          <span>
            Gõ <code>{CONFIRM_PHRASE}</code> để xác nhận
          </span>
          <input
            autoFocus
            value={confirmText}
            onChange={(event) => setConfirmText(event.target.value)}
            placeholder={CONFIRM_PHRASE}
            disabled={busy || !overdue}
          />
        </label>

        <div className="wizard-actions">
          <button type="button" className="btn" onClick={onCancel} disabled={busy}>
            Huỷ
          </button>
          <button
            type="button"
            className="btn danger"
            onClick={handlePurge}
            disabled={!canPurge || busy}
          >
            {busy ? "Đang xoá…" : "Xoá vĩnh viễn"}
          </button>
        </div>
      </div>
    </div>
  );
}
