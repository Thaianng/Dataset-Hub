import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { ApiError, trashDataset } from "../../api/client";
import { useToast } from "../../components/ui/toast";
import { ConfirmDialog } from "../../components/ui/confirm-dialog";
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
}): React.JSX.Element {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  async function handleTrash(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await trashDataset(dataset.dataset_id);
      toast.success(translate("Đã chuyển vào Trash"), translate("Có thể khôi phục từ trang Trash."));
      onTrashed();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      setBusy(false);
    }
  }

  return (
    <ConfirmDialog
      open
      onOpenChange={(next) => {
        if (!next) onCancel();
      }}
      title={formatMessage("Chuyển \"{0}\" vào Trash?", [String(dataset.pretty_name)])}
      description={translate("Dataset sẽ ẩn khỏi tìm kiếm và danh sách thông thường ngay lập tức, nhưng vẫn khôi phục được trong 7 ngày tới từ trang Trash. Sau 7 ngày bạn có thể xoá vĩnh viễn từ đó.")}
      error={error}
      confirmLabel={translate("Chuyển vào Trash")}
      busyLabel={translate("Đang chuyển…")}
      onConfirm={handleTrash}
      busy={busy}
      tone="destructive"
    />
  );
}
