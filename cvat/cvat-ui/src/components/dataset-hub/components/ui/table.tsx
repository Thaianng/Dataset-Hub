import * as React from "react";
import { cn } from "../../lib/utils";

/* Bảng dày kiểu công cụ dữ liệu: hàng 44px, header dính, hover đổi
   nền thay vì nhấc bóng. Bọc trong khung cuộn ngang riêng để bảng
   rộng không đẩy cả trang trượt ngang trên màn hình nhỏ. */

export function TableWrap({ className, ...props }: React.HTMLAttributes<HTMLDivElement>): React.JSX.Element {
  return (
    <div
      className={cn(
        "w-full overflow-x-auto rounded-[var(--radius-lg)] border",
        "border-[var(--color-border)] bg-[var(--color-surface)]",
        "shadow-[var(--shadow-sm)]",
        className,
      )}
      {...props}
    />
  );
}

export function Table({ className, ...props }: React.TableHTMLAttributes<HTMLTableElement>): React.JSX.Element {
  return (
    <table
      className={cn("w-full border-collapse text-left text-[13.5px]", className)}
      {...props}
    />
  );
}

export function THead({ className, ...props }: React.HTMLAttributes<HTMLTableSectionElement>): React.JSX.Element {
  return (
    <thead
      className={cn(
        "sticky top-0 z-10 bg-[var(--color-surface-sunken)]",
        "[&_th]:h-10 [&_th]:px-3 [&_th]:text-[12px] [&_th]:font-semibold",
        "[&_th]:uppercase [&_th]:tracking-wide [&_th]:text-[var(--color-muted-foreground)]",
        "[&_th]:border-b [&_th]:border-[var(--color-border)]",
        className,
      )}
      {...props}
    />
  );
}

export function TBody({ className, ...props }: React.HTMLAttributes<HTMLTableSectionElement>): React.JSX.Element {
  return (
    <tbody
      className={cn(
        "[&_td]:h-[var(--spacing-row)] [&_td]:px-3 [&_td]:align-middle",
        "[&_tr]:border-b [&_tr]:border-[var(--color-border)] [&_tr:last-child]:border-0",
        "[&_tr]:transition-colors [&_tr]:duration-150",
        "[&_tr:hover]:bg-[var(--color-surface-sunken)]",
        className,
      )}
      {...props}
    />
  );
}

/** Cột sắp xếp được — mũi tên chỉ hiện khi cột đang active. */
export function SortableTh({
  active,
  direction = "asc",
  children,
  className,
  ...props
}: React.ThHTMLAttributes<HTMLTableCellElement> & {
  active?: boolean;
  direction?: "asc" | "desc";
}): React.JSX.Element {
  return (
    <th
      scope="col"
      aria-sort={active ? (direction === "asc" ? "ascending" : "descending") : "none"}
      className={cn("cursor-pointer select-none hover:text-[var(--color-foreground)]", className)}
      {...props}
    >
      <span className="inline-flex items-center gap-1">
        {children}
        <span
          aria-hidden="true"
          className={cn(
            "text-[10px] transition-opacity",
            active ? "opacity-100 text-[var(--color-primary)]" : "opacity-0",
          )}
        >
          {direction === "asc" ? "▲" : "▼"}
        </span>
      </span>
    </th>
  );
}
