import { translate } from "i18n";
import { cn } from "../../lib/utils";

/** Giữ nguyên bố cục trong lúc tải để trang không giật khi dữ liệu về. */
export function Skeleton({ className, ...props }: React.HTMLAttributes<HTMLDivElement>): React.JSX.Element {
  return <div className={cn("dh-skeleton", className)} aria-hidden="true" {...props} />;
}

export function TableSkeleton({ rows = 6, cols = 5 }: { rows?: number; cols?: number }): React.JSX.Element {
  return (
    <div role="status" aria-busy="true" aria-label={translate("Đang tải dữ liệu")}>
      {Array.from({ length: rows }).map((_, r) => (
        <div
          key={r}
          className="flex items-center gap-4 border-b border-[var(--color-border)] px-3"
          style={{ height: "var(--spacing-row)" }}
        >
          {Array.from({ length: cols }).map((_column, c) => (
            <Skeleton
              key={c}
              className="h-3.5"
              style={{ width: c === 0 ? "28%" : `${Math.max(10, 18 - c * 2)}%` }}
            />
          ))}
        </div>
      ))}
    </div>
  );
}

/* Khung xương cho danh sách thẻ (nguồn, yêu cầu publish, người dùng…).
   Thay cho một dòng "Đang tải…": dòng chữ chiếm 20px rồi biến mất, nên
   trang giật một nhịp khi danh sách thật đổ vào. */
export function ListSkeleton({
  rows = 3,
  height = 64,
  label = translate("Đang tải"),
}: {
  rows?: number;
  height?: number;
  label?: string;
}): React.JSX.Element {
  return (
    <div
      className="flex flex-col gap-2 py-1"
      role="status"
      aria-busy="true"
      aria-label={label}
    >
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton
          key={i}
          className="rounded-[var(--radius-lg)]"
          style={{ height }}
        />
      ))}
    </div>
  );
}

/* Khung xương cho khối chi tiết: một dòng tiêu đề ngắn + vài dòng nội
   dung, dùng khi vùng tải là một panel chứ không phải danh sách. */
export function PanelSkeleton({ lines = 3, label = translate("Đang tải") }: { lines?: number; label?: string }): React.JSX.Element {
  return (
    <div className="flex flex-col gap-2 py-1" role="status" aria-busy="true" aria-label={label}>
      <Skeleton className="h-3.5 w-1/3" />
      {Array.from({ length: lines }).map((_, i) => (
        <Skeleton key={i} className="h-3" style={{ width: `${88 - i * 14}%` }} />
      ))}
    </div>
  );
}
