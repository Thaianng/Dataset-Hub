import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "../../lib/utils";

/* Mỗi trạng thái backend gắn CỐ ĐỊNH với một màu, dùng như nhau ở
   mọi tab. Trước đây .badge-frozen và .pill tự chọn màu riêng nên
   cùng một trạng thái hiện ra hai kiểu ở hai màn khác nhau. */
const badgeVariants = cva(
  "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 " +
    "text-[12px] font-semibold leading-5 whitespace-nowrap",
  {
    variants: {
      tone: {
        neutral:
          "bg-[var(--color-neutral-subtle)] text-[var(--color-neutral)] border-[var(--color-border)]",
        success:
          "bg-[var(--color-success-subtle)] text-[var(--color-success)] border-green-200",
        info:
          "bg-[var(--color-info-subtle)] text-[var(--color-info)] border-cyan-200",
        warning:
          "bg-[var(--color-warning-subtle)] text-[var(--color-warning)] border-amber-200",
        frozen:
          "bg-[var(--color-frozen-subtle)] text-[var(--color-frozen)] border-violet-200",
        danger:
          "bg-[var(--color-destructive-subtle)] text-[var(--color-destructive)] border-rose-200",
        brand:
          "bg-[var(--color-primary-subtle)] text-[var(--color-primary)] border-[var(--color-primary-subtle-border)]",
      },
    },
    defaultVariants: { tone: "neutral" },
  },
);

export type BadgeTone = NonNullable<VariantProps<typeof badgeVariants>["tone"]>;

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
  VariantProps<typeof badgeVariants> {
  /** Chấm tròn dẫn màu — giúp phân biệt khi người dùng mù màu. */
  dot?: boolean;
}

export function Badge({
  className, tone, dot = false, children, ...props
}: BadgeProps): React.JSX.Element {
  return (
    <span className={cn(badgeVariants({ tone }), className)} {...props}>
      {dot && <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />}
      {children}
    </span>
  );
}

export { badgeVariants };
