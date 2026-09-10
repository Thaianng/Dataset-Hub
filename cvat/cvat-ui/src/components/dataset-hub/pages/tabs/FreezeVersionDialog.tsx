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
}) {
  const [datasetVersion, setDatasetVersion] = useState("");
  // Người tạo KHÔNG gõ tay: lấy từ chính API key đang dùng, cùng cách với
  // NewDatasetPage. Ô text tự do cũ cho phép hai người cùng bộ ghi hai cái tên
  // khác nhau vào cùng một chuỗi version, và không cái nào buộc phải khớp user
  // thật — server giờ ghi đè bằng danh tính đã xác thực
  // (deps.py::stamp_creator), ô này chỉ còn là hiển thị.
  // Rỗng = chưa tải xong /v1/me, chặn submit cho tới lúc đó.
  const createdBy = useCurrentUser()?.display_name ?? "";
  const [train, setTrain] = useState(80);
  const [val, setVal] = useState(10);
  const [test, setTest] = useState(10);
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
        if (active) timer = setTimeout(() => void refresh(), 3000);
      }
    };
    void refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [datasetId]);

  const splitTotal = train + val + test;
  const synchronized = review !== null && review.tasks.every((task) => task.state === "synced");
  const valid = datasetVersion.trim() !== "" && createdBy.trim() !== "" && splitTotal === 100 &&
    !reviewError && review !== null && dataset.n_assets > 0;

  async function handleSubmit() {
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
        split: { train, val, test },
      });
      toast.success(
        "Đã tạo phiên bản — chờ admin duyệt",
        `${datasetName} · ${datasetVersion.trim()} — split ${train}/${val}/${test}`,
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
          <DialogTitle>Đóng băng phiên bản mới</DialogTitle>
          <DialogDescription>
            Lưu ảnh và nhãn hiện tại, kể cả job đang làm dở. Nhấn Save trong CVAT trước khi tạo.
            Phiên bản sẽ chờ admin duyệt riêng để dùng cho train.
          </DialogDescription>
        </DialogHeader>

        <p role="status" aria-live="polite" data-testid="cvat-version-preview" className="mb-4 text-sm">
          {reviewError ? `Không tải được trạng thái: ${reviewError}` : !review ? "Đang kiểm tra nhãn…" :
            review.managed ? `${dataset.n_assets} ảnh sẽ được chốt, gồm cả ${review.pending_images} ảnh trong job chưa duyệt.` :
              `${dataset.n_assets} ảnh sẽ được đưa vào version.`}
          {review && !synchronized && " Backend sẽ đồng bộ các thay đổi đã Save trước khi chốt."}
          {dataset.n_assets === 0 && " Cần có ảnh trong dataset trước khi tạo phiên bản."}
        </p>

        <div className="flex flex-col gap-3.5">
          <Field label="Tên phiên bản" required htmlFor="freeze-version-name">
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
            label="Người tạo"
            htmlFor="freeze-created-by"
            hint={createdBy ? undefined : "Đang lấy thông tin tài khoản…"}
          >
            <Input id="freeze-created-by" value={createdBy || "đang tải…"} readOnly disabled />
          </Field>

          <div className="flex flex-col gap-2">
            <div className="flex items-baseline justify-between">
              <span className="text-[12.5px] font-semibold text-[var(--color-muted-foreground)]">
                Phân bổ dữ liệu
              </span>
              <strong
                className={
                  splitTotal === 100
                    ? "text-[13px] tabular-nums text-[var(--color-success)]"
                    : "text-[13px] tabular-nums text-[var(--color-destructive)]"
                }
              >
                {splitTotal}%
              </strong>
            </div>

            {/* Thanh xem trước dùng token trạng thái thay vì mã màu gõ tay:
                cùng ba màu này còn xuất hiện ở badge và biểu đồ khác. */}
            <div
              className="flex h-2 overflow-hidden rounded-full bg-[var(--color-surface-sunken)]"
              aria-label={`Tổng phân bổ ${splitTotal}%`}
            >
              <i style={{ width: `${train}%`, background: "var(--color-info)" }} />
              <i style={{ width: `${val}%`, background: "var(--color-frozen)" }} />
              <i style={{ width: `${test}%`, background: "var(--color-success)" }} />
            </div>

            <div className="grid grid-cols-3 gap-2">
              <Field label="Train %" htmlFor="freeze-train">
                <Input
                  id="freeze-train"
                  type="number"
                  min={0}
                  max={100}
                  value={train}
                  onChange={(event) => setTrain(Number(event.target.value))}
                  disabled={busy}
                  className="tabular-nums"
                />
              </Field>
              <Field label="Val %" htmlFor="freeze-val">
                <Input
                  id="freeze-val"
                  type="number"
                  min={0}
                  max={100}
                  value={val}
                  onChange={(event) => setVal(Number(event.target.value))}
                  disabled={busy}
                  className="tabular-nums"
                />
              </Field>
              <Field label="Test %" htmlFor="freeze-test">
                <Input
                  id="freeze-test"
                  type="number"
                  min={0}
                  max={100}
                  value={test}
                  onChange={(event) => setTest(Number(event.target.value))}
                  disabled={busy}
                  className="tabular-nums"
                />
              </Field>
            </div>

            {splitTotal !== 100 && (
              <p className="text-[12px] text-[var(--color-destructive)]">
                Tổng train + val + test phải bằng 100%.
              </p>
            )}
          </div>
        </div>

        {error && (
          <p
            role="alert"
            className="mt-4 rounded-[var(--radius-md)] border border-rose-200 bg-[var(--color-destructive-subtle)] px-3 py-2 text-[12.5px] text-[var(--color-destructive)]"
          >
            {error}
          </p>
        )}

        <DialogFooter>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            Huỷ
          </Button>
          <Button variant="primary" onClick={handleSubmit} disabled={busy || !valid} data-testid="cvat-freeze-version">
            {busy ? "Đang chốt version…" : "Chốt version"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
