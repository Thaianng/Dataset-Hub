import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { ApiError, purgeDataset } from "../../api/client";
import { useToast } from "../../components/ui/toast";
import type { DatasetResponse } from "../../api/types";
import { ConfirmDialog } from "../../components/ui/confirm-dialog";
import { ConfirmPhraseInput } from "../../components/ui/confirm-phrase";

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
}): React.JSX.Element {
  const [confirmText, setConfirmText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const overdue = dataset.delete_at !== null && new Date(dataset.delete_at) <= new Date();
  const canPurge = overdue && confirmText === CONFIRM_PHRASE;

  async function handlePurge(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await purgeDataset(dataset.dataset_id);
      toast.success(translate("Đã xoá vĩnh viễn dataset"), formatMessage("{0} và toàn bộ dữ liệu đã bị xoá, không khôi phục được.", [String(dataset.pretty_name)]));
      onPurged();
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
      title={formatMessage("Xoá vĩnh viễn \"{0}\"?", [String(dataset.pretty_name)])}
      description={
        <>{`${translate("Xoá hẳn khỏi Trash: toàn bộ task CVAT và project gán nhãn cũ của dataset này, bộ nhãn, alias ảnh, ingest source và version. Ảnh gốc trong kho (blobs) không còn dataset nào tham chiếu cũng sẽ bị xoá thật.")} `}<strong>{translate("Không thể hoàn tác.")}</strong>
        </>
      }
      error={error}
      confirmLabel={translate("Xoá vĩnh viễn")}
      busyLabel={translate("Đang xoá…")}
      onConfirm={handlePurge}
      busy={busy}
      disabled={!canPurge}
      tone="destructive"
    >
      {!overdue && dataset.delete_at && (
        <p className="mt-4 rounded-[var(--radius-md)] border border-amber-200 bg-[var(--color-warning-subtle)] px-3 py-2 text-[12.5px] leading-relaxed text-[var(--color-warning)]">{`${translate("Chưa hết hạn giữ 7 ngày (đến")} `}{new Date(dataset.delete_at).toLocaleString(intlLocale)}{translate("). Không thể xoá vĩnh viễn cho tới lúc đó — hãy khôi phục nếu muốn giữ lại, hoặc quay lại sau.")}</p>
      )}
      <ConfirmPhraseInput
        phrase={CONFIRM_PHRASE}
        value={confirmText}
        onChange={setConfirmText}
        disabled={busy || !overdue}
        id="purge-confirm"
      />
    </ConfirmDialog>
  );
}
