import { translate } from "i18n";
import { useEffect, useRef } from "react";
import { cn } from "../../lib/utils";

/* Ô gõ cụm từ xác nhận cho các thao tác không hoàn tác được. Bắt gõ tay
   thay vì chỉ bấm OK để một cú click lỡ không xoá mất dataset. */
export function ConfirmPhraseInput({
  phrase,
  value,
  onChange,
  disabled = false,
  id = "confirm-phrase",
}: {
  phrase: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  id?: string;
}): React.JSX.Element {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); }, []);
  const matched = value === phrase;
  return (
    <div className="mt-4 flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[12.5px] font-semibold text-[var(--color-muted-foreground)]">{translate("Gõ")}{" "}
        <code className="rounded-[var(--radius-sm)] bg-[var(--color-surface-sunken)] px-1.5 py-0.5 font-mono text-[12px] text-[var(--color-foreground)]">
          {phrase}
        </code>{" "}{translate("để xác nhận")}</label>
      <input
        id={id}
        ref={input}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={phrase}
        disabled={disabled}
        autoComplete="off"
        spellCheck={false}
        aria-describedby={`${id}-state`}
        className={cn(
          "h-9 rounded-[var(--radius-md)] border px-3 font-mono text-[13px]",
          "bg-[var(--color-surface)] text-[var(--color-foreground)]",
          "outline-none transition-colors duration-150",
          "disabled:cursor-not-allowed disabled:opacity-60",
          matched ?
            "border-[var(--color-success)]" :
            "border-[var(--color-border-strong)] focus:border-[var(--color-primary)]",
        )}
      />
      {/* Trạng thái khớp nói bằng chữ chứ không chỉ bằng màu viền — người
          không phân biệt được màu vẫn biết đã gõ đúng chưa. */}
      <span id={`${id}-state`} className="sr-only" aria-live="polite">
        {matched ? translate("Cụm từ xác nhận đã khớp") : translate("Cụm từ xác nhận chưa khớp")}
      </span>
    </div>
  );
}
