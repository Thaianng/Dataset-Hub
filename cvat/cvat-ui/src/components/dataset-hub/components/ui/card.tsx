import * as React from "react";
import { cn } from "../../lib/utils";

/* Card nổi lên nhờ nền trắng trên nền off-white, không nhờ bóng đổ
   dày — nên nhiều card cạnh nhau vẫn phẳng và dễ đọc. */
export function Card({ className, ...props }: React.HTMLAttributes<HTMLDivElement>): React.JSX.Element {
  return (
    <div
      className={cn(
        "rounded-[var(--radius-lg)] border border-[var(--color-border)]",
        "bg-[var(--color-surface)] shadow-[var(--shadow-sm)]",
        className,
      )}
      {...props}
    />
  );
}

export function CardHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>): React.JSX.Element {
  return (
    <div
      className={cn("flex flex-col gap-1 border-b border-[var(--color-border)] px-5 py-4", className)}
      {...props}
    />
  );
}

export function CardTitle({ className, children, ...props }: React.HTMLAttributes<HTMLHeadingElement>): React.JSX
  .Element {
  return (
    <h3
      className={cn("text-[15px] font-bold text-[var(--color-foreground)]", className)}
      {...props}
    >{children}</h3>
  );
}

export function CardDescription({ className, ...props }: React.HTMLAttributes<HTMLParagraphElement>): React.JSX
  .Element {
  return (
    <p className={cn("text-[13px] text-[var(--color-muted-foreground)]", className)} {...props} />
  );
}

export function CardContent({ className, ...props }: React.HTMLAttributes<HTMLDivElement>): React.JSX.Element {
  return <div className={cn("px-5 py-4", className)} {...props} />;
}
