import { useState } from "react";
import { ApiError, deleteDataset } from "../../api/client";
import type { DatasetResponse } from "../../api/types";

const CONFIRM_PHRASE = "DELETE ALL";

/**
 * Xoá là hành động không hoàn tác và ảnh hưởng project Label Studio cùng toàn
 * bộ dữ liệu registry của dataset — bắt gõ đúng "DELETE ALL" thay vì chỉ bấm
 * OK trên window.confirm, để không xoá nhầm khi tay lỡ click.
 */
export default function DeleteDatasetDialog({
  dataset,
  onDeleted,
  onCancel,
}: {
  dataset: DatasetResponse;
  onDeleted: () => void;
  onCancel: () => void;
}) {
  const [confirmText, setConfirmText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canDelete = confirmText === CONFIRM_PHRASE;

  async function handleDelete() {
    setBusy(true);
    setError(null);
    try {
      await deleteDataset(dataset.dataset_id);
      onDeleted();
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
        aria-labelledby="delete-dataset-title"
        onClick={(event) => event.stopPropagation()}
      >
        <h2 id="delete-dataset-title">Xoá dataset "{dataset.pretty_name}"?</h2>
        <p className="empty-hint">
          Xoá <code>{dataset.slug}</code>, toàn bộ project của dataset này trên Label Studio, bộ
          nhãn (annotation_sets), alias ảnh, ingest source và version. Ảnh gốc trong kho (blobs)
          không bị xoá nếu đang được dataset khác dùng chung. <strong>Không thể hoàn tác.</strong>
        </p>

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
            disabled={busy}
          />
        </label>

        <div className="wizard-actions">
          <button type="button" className="btn" onClick={onCancel} disabled={busy}>
            Huỷ
          </button>
          <button
            type="button"
            className="btn danger"
            onClick={handleDelete}
            disabled={!canDelete || busy}
          >
            {busy ? "Đang xoá…" : "Xoá vĩnh viễn"}
          </button>
        </div>
      </div>
    </div>
  );
}
