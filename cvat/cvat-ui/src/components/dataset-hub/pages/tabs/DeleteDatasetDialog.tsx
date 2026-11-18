import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { ApiError, deleteDataset } from "../../api/client";
import { useToast } from "../../components/ui/toast";
import type { DatasetResponse } from "../../api/types";
import { ConfirmDialog } from "../../components/ui/confirm-dialog";
import { ConfirmPhraseInput } from "../../components/ui/confirm-phrase";

const CONFIRM_PHRASE = "DELETE ALL";

/**
 * Xoá là hành động không hoàn tác và ảnh hưởng task CVAT cùng toàn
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
}): React.JSX.Element {
  const [confirmText, setConfirmText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const canDelete = confirmText === CONFIRM_PHRASE;

  async function handleDelete(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await deleteDataset(dataset.dataset_id);
      toast.success(translate("Đã chuyển dataset vào Trash"), translate("Có thể khôi phục từ trang Trash."));
      onDeleted();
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
      title={formatMessage("Xoá dataset \"{0}\"?", [String(dataset.pretty_name)])}
      description={
        <>{`${translate("Xoá")} `}<code>{dataset.slug}</code>{translate(", toàn bộ task CVAT và project gán nhãn cũ của dataset này, bộ nhãn (annotation_sets), alias ảnh, ingest source và version. Ảnh gốc trong kho (blobs) không bị xoá nếu đang được dataset khác dùng chung.")}{" "}
          <strong>{translate("Không thể hoàn tác.")}</strong>
        </>
      }
      error={error}
      confirmLabel={translate("Xoá vĩnh viễn")}
      busyLabel={translate("Đang xoá…")}
      onConfirm={handleDelete}
      busy={busy}
      disabled={!canDelete}
      tone="destructive"
    >
      <ConfirmPhraseInput
        phrase={CONFIRM_PHRASE}
        value={confirmText}
        onChange={setConfirmText}
        disabled={busy}
        id="delete-confirm"
      />
    </ConfirmDialog>
  );
}
