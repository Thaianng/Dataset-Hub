import { translate } from "i18n";
import * as React from "react";
import {
  AlertTriangle, CheckCircle2, Info, X,
} from "lucide-react";
import { cn } from "../../lib/utils";

/* Các thao tác nặng (đóng băng phiên bản, gửi duyệt, xoá) trước đây chỉ
   báo khi LỖI: thành công thì hộp thoại lặng lẽ đóng, người dùng không
   biết việc đã chạy hay chưa và thường bấm lại lần nữa.

   Toast neo ở góc phải dưới, tự biến mất, và không chặn thao tác tiếp
   theo — khác với hộp thoại xác nhận. Lỗi thì KHÔNG tự tắt: người dùng
   cần đủ thời gian đọc và chép mã lỗi. */

export type ToastTone = "success" | "error" | "info";

export interface Toast {
  id: number;
  tone: ToastTone;
  title: string;
  description?: string;
}

interface ToastContextValue {
  toast: (t: Omit<Toast, "id">) => void;
  success: (title: string, description?: string) => void;
  error: (title: string, description?: string) => void;
  info: (title: string, description?: string) => void;
}

const ToastContext = React.createContext<ToastContextValue | null>(null);

/** Lỗi ở lại cho tới khi người dùng đóng; thành công tự tắt sau 5 giây. */
const AUTO_DISMISS_MS: Record<ToastTone, number | null> = {
  success: 5000,
  info: 5000,
  error: null,
};

const TONE_STYLE: Record<ToastTone, { icon: React.ReactNode; cls: string }> = {
  success: {
    icon: <CheckCircle2 />,
    cls: "border-green-200 bg-[var(--color-success-subtle)] text-[var(--color-success)]",
  },
  error: {
    icon: <AlertTriangle />,
    cls: "border-rose-200 bg-[var(--color-destructive-subtle)] text-[var(--color-destructive)]",
  },
  info: {
    icon: <Info />,
    cls: "border-cyan-200 bg-[var(--color-info-subtle)] text-[var(--color-info)]",
  },
};

export function ToastProvider({ children }: { children: React.ReactNode }): React.JSX.Element {
  const [toasts, setToasts] = React.useState<Toast[]>([]);
  const nextId = React.useRef(1);

  const dismiss = React.useCallback((id: number) => {
    setToasts((list) => list.filter((t) => t.id !== id));
  }, []);

  const toast = React.useCallback(
    (t: Omit<Toast, "id">) => {
      const id = nextId.current++;
      setToasts((list) => [...list, { ...t, id }]);
      const ms = AUTO_DISMISS_MS[t.tone];
      if (ms !== null) window.setTimeout(() => dismiss(id), ms);
    },
    [dismiss],
  );

  const value = React.useMemo<ToastContextValue>(
    () => ({
      toast,
      success: (title, description) => toast({ tone: "success", title, description }),
      error: (title, description) => toast({ tone: "error", title, description }),
      info: (title, description) => toast({ tone: "info", title, description }),
    }),
    [toast],
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      {/* aria-live polite: đọc sau khi người dùng dừng thao tác, không
          cắt ngang trình đọc màn hình đang nói. */}
      <div
        role="status"
        aria-live="polite"
        className="pointer-events-none fixed bottom-4 right-4 z-(--z-toast) flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2"
      >
        {toasts.map((t) => {
          const style = TONE_STYLE[t.tone];
          return (
            <div
              key={t.id}
              className={cn(
                "dh-animate-toast pointer-events-auto flex items-start gap-2.5 rounded-[var(--radius-lg)]",
                "border p-3 shadow-[var(--shadow-lg)] [&>svg]:mt-0.5 [&>svg]:size-4 [&>svg]:shrink-0",
                style.cls,
              )}
            >
              {style.icon}
              <div className="min-w-0 flex-1">
                <p className="text-[13.5px] font-bold">{t.title}</p>
                {t.description && (
                  <p className="mt-0.5 text-[12.5px] leading-relaxed break-words opacity-90">
                    {t.description}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => dismiss(t.id)}
                className="shrink-0 cursor-pointer rounded-[var(--radius-sm)] p-0.5 opacity-60 transition-opacity hover:opacity-100"
              >
                <X className="size-3.5" />
                <span className="sr-only">{translate("Đóng thông báo")}</span>
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = React.useContext(ToastContext);
  if (!ctx) throw new Error(translate("useToast phải được dùng bên trong <ToastProvider>"));
  return ctx;
}
