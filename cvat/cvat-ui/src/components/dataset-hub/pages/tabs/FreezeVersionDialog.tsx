import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import { ApiError, freezeVersion, getCVATReviewSummary } from "../../api/client";
import type { CVATReviewSummary, DatasetResponse } from "../../api/types";
import { useToast } from "../../components/ui/toast";
import { useCurrentUser } from "../../api/useCurrentUser";
import { Button } from "../../components/ui/button";
import { Field, Input } from "../../components/ui/field";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "../../components/ui/dialog";

export default function FreezeVersionDialog({
  dataset,
  datasetId,
  datasetName,
  onClose,
  onFrozen,
}: {
  dataset: DatasetResponse;
  datasetId: string;
  datasetName: string;
  onClose: () => void;
  onFrozen: () => void;
}): React.JSX.Element {
  const [datasetVersion, setDatasetVersion] = useState("");
  // Người tạo KHÔNG gõ tay: lấy từ chính API key đang dùng, cùng cách với
  // NewDatasetPage. Ô text tự do cũ cho phép hai người cùng bộ ghi hai cái tên
  // khác nhau vào cùng một chuỗi version, và không cái nào buộc phải khớp user
  // thật — server giờ ghi đè bằng danh tính đã xác thực
  // (deps.py::stamp_creator), ô này chỉ còn là hiển thị.
  // Rỗng = chưa tải xong /v1/me, chặn submit cho tới lúc đó.
  const createdBy = useCurrentUser()?.display_name ?? "";
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();
  const [review, setReview] = useState<CVATReviewSummary | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async (): Promise<void> => {
      try {
        const result = await getCVATReviewSummary(datasetId);
        if (active) { setReview(result); setReviewError(null); }
      } catch (reason) {
        if (active) setReviewError(reason instanceof Error ? reason.message : String(reason));
      } finally {
        if (active) timer = setTimeout(() => { void refresh(); }, 3000);
      }
    };
    void refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [datasetId]);

  const synchronized = review !== null && review.tasks.every((task) => task.state === "synced");
  const valid = datasetVersion.trim() !== "" && createdBy.trim() !== "" &&
    !reviewError && review !== null && review.engagement_id === null && dataset.n_assets > 0;

  async function handleSubmit(): Promise<void> {
    if (!valid) return;
    setBusy(true);
    setError(null);
    try {
      await freezeVersion({
        dataset_name: datasetName,
        dataset_version: datasetVersion.trim(),
        dataset_id: datasetId,
        created_by: createdBy.trim(),
        selector: { dataset_id: datasetId },
        split: { train: 100, val: 0, test: 0 },
      });
      toast.success(
        translate("Đã tạo phiên bản — chờ admin duyệt"),
        `${datasetName} · ${datasetVersion.trim()}`,
      );
      onFrozen();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      setBusy(false);
    }
  }

  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!busy && !next) onClose();
      }}
    >
      <DialogContent hideClose={busy}>
        <DialogHeader>
          <DialogTitle>{translate("Đóng băng phiên bản mới")}</DialogTitle>
          <DialogDescription>{translate("Lưu ảnh và nhãn đã nghiệm thu. Nhãn CVAT đang làm hoặc chờ duyệt không được đưa vào phiên bản. Phiên bản sẽ chờ admin duyệt riêng để dùng cho train.")}</DialogDescription>
        </DialogHeader>

        <p role="status" aria-live="polite" data-testid="cvat-version-preview" className="mb-4 text-sm">
          {reviewError ? formatMessage("Không tải được trạng thái: {0}", [String(reviewError)]) : !review ? translate("Đang kiểm tra nhãn…") :
            review.engagement_id !== null ? review.released_version ?
              formatMessage("Đợt giao đã có phiên bản {0}. Kết thúc đợt giao trước khi tạo thêm phiên bản.", [String(review.released_version)]) :
              translate("Phiên bản sẽ tự tạo khi admin nghiệm thu hết đợt giao.") : review.managed ?
              formatMessage("{0} ảnh; chỉ dùng nhãn CVAT đã được admin nghiệm thu.", [String(dataset.n_assets)]) :
              formatMessage("{0} ảnh sẽ được đưa vào version.", [String(dataset.n_assets)])}
          {review?.release_error && formatMessage("Lỗi phát hành: {0}", [String(review.release_error)])}
          {review && review.engagement_id === null && !synchronized && ` ${translate("Đang chờ đồng bộ CVAT.")}`}
          {dataset.n_assets === 0 && ` ${translate("Cần có ảnh trong dataset trước khi tạo phiên bản.")}`}
        </p>

        <div className="flex flex-col gap-3.5">
          <Field label={translate("Tên phiên bản")} required htmlFor="freeze-version-name">
            <Input
              id="freeze-version-name"
              autoFocus
              value={datasetVersion}
              onChange={(event) => setDatasetVersion(event.target.value)}
              placeholder="v1.0.0"
              disabled={busy}
            />
          </Field>

          {/* createdBy lấy từ /v1/me. Trong lúc chờ, nút submit bị khoá —
              nói rõ lý do thay vì để người dùng nhìn một nút xám. */}
          <Field
            label={translate("Người tạo")}
            htmlFor="freeze-created-by"
            hint={createdBy ? undefined : translate("Đang lấy thông tin tài khoản…")}
          >
            <Input id="freeze-created-by" value={createdBy || "đang tải…"} readOnly disabled />
          </Field>

        </div>

        {error && (
          <p
            role="alert"
            className=
              "mt-4 rounded-[var(--radius-md)] border border-rose-200 bg-[var(--color-destructive-subtle)] px-3 py-2 text-[12.5px] text-[var(--color-destructive)]"
          >
            {error}
          </p>
        )}

        <DialogFooter>
          <Button variant="secondary" onClick={onClose} disabled={busy}>{translate("Huỷ")}</Button>
          <Button variant="primary" onClick={handleSubmit} disabled={busy || !valid} data-testid="cvat-freeze-version">
            {busy ? translate("Đang chốt version…") : translate("Chốt version")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
