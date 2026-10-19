import * as React from "react";
import { cn } from "../../lib/utils";

/* Trường nhập dùng chung cho các hộp thoại. Nhãn gắn với ô bằng htmlFor
   để bấm vào nhãn là focus vào ô — các <label> bọc ngoài trước đây làm
   được điều đó, nhưng mất liên kết khi ô nằm trong component con. */
export function Field({
  label,
  hint,
  required = false,
  htmlFor,
  children,
  className,
}: {
  label: React.ReactNode;
  hint?: React.ReactNode;
  required?: boolean;
  htmlFor: string;
  children: React.ReactNode;
  className?: string;
}): React.JSX.Element {
  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      <label
        htmlFor={htmlFor}
        className="text-[12.5px] font-semibold text-[var(--color-muted-foreground)]"
      >
        {label}
        {required && <span className="ml-0.5 text-[var(--color-primary)]">*</span>}
      </label>
      {children}
      {hint && <p className="text-[11.5px] text-[var(--color-muted-foreground)]">{hint}</p>}
    </div>
  );
}

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <input
      ref={ref}
      className={cn(
        "h-9 w-full rounded-[var(--radius-md)] border border-[var(--color-border-strong)]",
        "bg-[var(--color-surface)] px-3 text-[13.5px] text-[var(--color-foreground)]",
        "outline-none transition-colors duration-150",
        "placeholder:text-[var(--color-muted-foreground)]",
        "focus:border-[var(--color-primary)]",
        "disabled:cursor-not-allowed disabled:bg-[var(--color-surface-sunken)] disabled:opacity-70",
        "read-only:bg-[var(--color-surface-sunken)]",
        className,
      )}
      {...props}
    />
  ),
);
Input.displayName = "Input";
