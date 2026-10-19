import * as React from "react";
import { cn } from "../../lib/utils";

/* Màn rỗng phải nói được: đang thiếu gì, và làm gì tiếp theo.
   Để trắng trơn là bỏ rơi người dùng đúng lúc họ cần chỉ dẫn nhất. */
export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
  className?: string;
}): React.JSX.Element {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center gap-3 px-6 py-16 text-center",
        className,
      )}
    >
      {icon && (
        <div
          className={cn(
            "mb-1 grid size-12 place-items-center rounded-full",
            "bg-[var(--color-surface-sunken)] text-[var(--color-muted-foreground)]",
            "[&_svg]:size-6",
          )}
          aria-hidden="true"
        >
          {icon}
        </div>
      )}
      <p className="text-[15px] font-bold text-[var(--color-foreground)]">{title}</p>
      {description && (
        <p className="max-w-md text-[13.5px] leading-relaxed text-[var(--color-muted-foreground)]">
          {description}
        </p>
      )}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}
