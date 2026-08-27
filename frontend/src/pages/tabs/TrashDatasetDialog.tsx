import { useState } from "react";
import { ApiError, trashDataset } from "../../api/client";
import type { DatasetResponse } from "../../api/types";

/**
 * Soft delete: khác DeleteDatasetDialog ở chỗ có thể hoàn tác trong 7 ngày
 * (khôi phục từ trang Trash), nên không cần bắt gõ xác nhận — chỉ cảnh báo
 * dataset sẽ ẩn khỏi tìm kiếm ngay lập tức.
 */
export default function TrashDatasetDialog({
  dataset,
  onTrashed,
  onCancel,
}: {
  dataset: DatasetResponse;
  onTrashed: () => void;
  onCancel: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleTrash() {
    setBusy(true);
    setError(null);
    try {
      await trashDataset(dataset.dataset_id);
      onTrashed();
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
        aria-labelledby="trash-dataset-title"
        onClick={(event) => event.stopPropagation()}
      >
        <h2 id="trash-dataset-title">Chuyển "{dataset.pretty_name}" vào Trash?</h2>
        <p className="empty-hint">
          Dataset sẽ ẩn khỏi tìm kiếm và danh sách thông thường ngay lập tức, nhưng vẫn khôi phục
          được trong 7 ngày tới từ trang Trash. Sau 7 ngày bạn có thể xoá vĩnh viễn từ đó.
        </p>

        {error && <div className="note error">{error}</div>}

        <div className="wizard-actions">
          <button type="button" className="btn" onClick={onCancel} disabled={busy}>
            Huỷ
          </button>
          <button type="button" className="btn danger" onClick={handleTrash} disabled={busy}>
            {busy ? "Đang chuyển…" : "Chuyển vào Trash"}
          </button>
        </div>
      </div>
    </div>
  );
}
