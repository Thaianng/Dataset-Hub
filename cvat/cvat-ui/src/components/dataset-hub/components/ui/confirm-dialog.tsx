import { translate } from "i18n";
import * as React from "react";
import { Button } from "./button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "./dialog";

/* Khuôn chung cho các hộp thoại xác nhận.

   Bảy hộp thoại trước đây tự dựng bằng <div className="modal-overlay">,
   nên đều thiếu ba thứ mà bản thân thẻ div không tự có:
     - Esc không đóng được
     - focus thoát khỏi hộp thoại sau vài lần Tab (đo được: 2 lần)
     - trang nền vẫn cuộn được phía sau lớp phủ
   Radix Dialog lo cả ba, nên phần dùng chung gom về đây. */

export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  error,
  confirmLabel,
  busyLabel,
  cancelLabel = "Huỷ",
  onConfirm,
  busy = false,
  disabled = false,
  tone = "primary",
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: React.ReactNode;
  description?: React.ReactNode;
  /** Nội dung thêm giữa mô tả và nút: ô nhập xác nhận, tuỳ chọn… */
  children?: React.ReactNode;
  error?: string | null;
  confirmLabel: string;
  busyLabel?: string;
  cancelLabel?: string;
  onConfirm: () => void;
  busy?: boolean;
  disabled?: boolean;
  tone?: "primary" | "destructive";
}): React.JSX.Element {
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        // Đang chạy thì không cho đóng: đóng giữa chừng khiến người dùng
        // tưởng đã huỷ trong khi yêu cầu vẫn đang gửi đi.
        if (busy) return;
        onOpenChange(next);
      }}
    >
      <DialogContent hideClose={busy}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          {description && <DialogDescription>{description}</DialogDescription>}
        </DialogHeader>

        {children}

        {error && (
          <p
            role="alert"
            className="mt-4 rounded-[var(--radius-md)] border border-rose-200 bg-[var(--color-destructive-subtle)] px-3 py-2 text-[12.5px] text-[var(--color-destructive)]"
          >
            {error}
          </p>
        )}

        <DialogFooter>
          <Button variant="secondary" onClick={() => onOpenChange(false)} disabled={busy}>
            {cancelLabel}
          </Button>
          <Button variant={tone} onClick={onConfirm} disabled={busy || disabled}>
            {busy ? (busyLabel ?? translate("Đang xử lý…")) : confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
