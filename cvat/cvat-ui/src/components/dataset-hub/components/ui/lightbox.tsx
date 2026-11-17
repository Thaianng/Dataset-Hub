import { translate } from "i18n";
import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import {
  ChevronLeft, ChevronRight, ExternalLink, X,
} from "lucide-react";
import { cn } from "../../lib/utils";

/* Xem ảnh phóng to, điều hướng bằng phím mũi tên.

   Trước đây bấm vào thumbnail là mở tab mới tới ảnh gốc: người dùng
   phải rời khỏi trang rồi quay lại cho từng ảnh, và mất chỗ đang xem
   trong danh sách. Lightbox giữ họ ở lại và cho lướt qua các ảnh liền
   kề — thao tác thường gặp khi soát nhãn.

   Bọc Radix Dialog nên thừa hưởng bẫy focus, Esc và khoá cuộn nền. */

export interface LightboxItem {
  /** Ảnh đầy đủ. null khi mục này không phải ảnh đang xem. */
  src: string | null;
  /** Ảnh nhỏ hiện tạm trong lúc ảnh đầy đủ còn tải (thường đã có sẵn
      trong cache từ lúc xem lưới). */
  placeholder?: string | null;
  /** Link ảnh gốc, mở tab mới. */
  href?: string;
  title: string;
  subtitle?: string;
}

export function Lightbox({
  items,
  index,
  onIndexChange,
  onClose,
}: {
  items: LightboxItem[];
  /** null = đóng. */
  index: number | null;
  onIndexChange: (index: number) => void;
  onClose: () => void;
}): React.JSX.Element {
  const open = index !== null;
  const current = open ? items[index] : null;

  const go = React.useCallback(
    (delta: number) => {
      if (index === null || items.length === 0) return;
      // Xoay vòng: tới ảnh cuối bấm tiếp thì về đầu, không kẹt ở mép.
      onIndexChange(((index + delta) + items.length) % items.length);
    },
    [index, items.length, onIndexChange],
  );

  React.useEffect(() => {
    if (!open) return undefined;
    function onKey(event: KeyboardEvent): void {
      if (event.key === "ArrowRight") {
        event.preventDefault();
        go(1);
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        go(-1);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, go]);

  if (!current) return null;

  return (
    <DialogPrimitive.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogPrimitive.Portal container={document.querySelector<HTMLElement>(".dataset-hub-page")}>
        <DialogPrimitive.Overlay className="dh-animate-fade fixed inset-0 z-(--z-lightbox) bg-slate-950/80 backdrop-blur-sm" />
        <DialogPrimitive.Content
          className="dh-animate-dialog fixed inset-0 z-(--z-lightbox) flex flex-col outline-none"
          onOpenAutoFocus={(e) => e.preventDefault()}
        >
          <DialogPrimitive.Title className="sr-only">{current.title}</DialogPrimitive.Title>

          <header className="flex shrink-0 items-center gap-3 bg-slate-950/70 px-4 py-3 text-white backdrop-blur">
            <div className="min-w-0 flex-1">
              <p className="truncate text-[13.5px] font-semibold">{current.title}</p>
              {current.subtitle && (
                <p className="truncate font-mono text-[11.5px] text-white/60">{current.subtitle}</p>
              )}
            </div>
            <span className="shrink-0 text-[12px] tabular-nums text-white/60">
              {(index ?? 0) + 1} / {items.length}
            </span>
            {current.href && (
              <a
                href={current.href}
                target="_blank"
                rel="noreferrer"
                title={translate("Mở ảnh gốc trong tab mới")}
                className="shrink-0 rounded-[var(--radius-sm)] p-1.5 text-white/70 transition-colors hover:bg-white/10 hover:text-white"
              >
                <ExternalLink className="size-4" />
                <span className="sr-only">{translate("Mở ảnh gốc")}</span>
              </a>
            )}
            <DialogPrimitive.Close className="shrink-0 cursor-pointer rounded-[var(--radius-sm)] p-1.5 text-white/70 transition-colors hover:bg-white/10 hover:text-white">
              <X className="size-4" />
              <span className="sr-only">{translate("Đóng")}</span>
            </DialogPrimitive.Close>
          </header>

          <div className="relative flex min-h-0 flex-1 items-center justify-center px-14 pb-6">
            <LightboxImage
              key={current.src ?? current.title}
              src={current.src}
              placeholder={current.placeholder ?? null}
              alt={current.title}
            />

            {items.length > 1 && (
              <>
                <NavButton side="left" onClick={() => go(-1)} />
                <NavButton side="right" onClick={() => go(1)} />
              </>
            )}
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

/* Ảnh gốc có thể vài MB nên mất một lúc. Hiện thumbnail phóng to (mờ)
   ngay lập tức rồi chuyển sang ảnh nét khi tải xong — người dùng thấy nội
   dung ngay thay vì nhìn ô trống. */
function LightboxImage({
  src,
  placeholder,
  alt,
}: {
  src: string | null;
  placeholder: string | null;
  alt: string;
}): React.JSX.Element {
  const [loaded, setLoaded] = React.useState(false);

  if (!src && !placeholder) {
    return <div className="dh-skeleton h-3/4 w-2/3 rounded-[var(--radius-lg)] opacity-20" />;
  }

  return (
    <div className="relative flex h-full w-full items-center justify-center">
      {placeholder && !loaded && (
        <img
          src={placeholder}
          alt=""
          aria-hidden="true"
          className="absolute max-h-full max-w-full scale-[1.01] object-contain blur-sm"
        />
      )}
      {src && (
        <img
          src={src}
          alt={alt}
          onLoad={() => setLoaded(true)}
          className={cn(
            "max-h-full max-w-full object-contain transition-opacity duration-200",
            loaded ? "opacity-100" : "opacity-0",
          )}
        />
      )}
    </div>
  );
}

function NavButton({ side, onClick }: { side: "left" | "right"; onClick: () => void }): React.JSX.Element {
  const Icon = side === "left" ? ChevronLeft : ChevronRight;
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={side === "left" ? translate("Ảnh trước") : translate("Ảnh sau")}
      className={cn(
        "absolute top-1/2 grid size-10 -translate-y-1/2 cursor-pointer place-items-center",
        "rounded-full bg-white/10 text-white backdrop-blur transition-colors hover:bg-white/20",
        side === "left" ? "left-2" : "right-2",
      )}
    >
      <Icon className="size-5" />
    </button>
  );
}
