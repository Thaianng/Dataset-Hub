import { translate } from "i18n";
import { useRef } from "react";

const TOKENS =
  /(--[^\n]*|'(?:''|[^'])*'|\b(?:SELECT|DISTINCT|FROM|WHERE|AND|OR|NOT|NULL|IS|ILIKE|LIKE|LIMIT|OFFSET|ORDER|BY|GROUP|HAVING|AS|WITH|JOIN|ON|DESC|ASC|COUNT|AVG|SUM|MIN|MAX)\b|\b\d+\b)/gi;

export default function StudioEditor({ value, onChange, onRun }: {
  value: string; onChange: (next: string) => void; onRun: () => void;
}): JSX.Element {
  const preview = useRef<HTMLPreElement>(null);
  return <div className="studio-editor">
    <pre ref={preview} aria-hidden="true">{value.split(TOKENS).map((part, index) => <span key={index}
      className={part.startsWith("--") ? "sql-comment" : part.startsWith("'") ? "sql-string" :
        /^(SELECT|DISTINCT|FROM|WHERE|AND|OR|NOT|NULL|IS|ILIKE|LIKE|LIMIT|OFFSET|ORDER|BY|GROUP|HAVING|AS|WITH|JOIN|ON|DESC|ASC|COUNT|AVG|SUM|MIN|MAX)$/i.test(part) ? "sql-keyword" : ""}>{part}</span>)}{"\n"}</pre>
    <textarea data-testid="studio-sql-editor" aria-label={translate("SQL query")} value={value} spellCheck={false} maxLength={10000}
      onChange={(event) => onChange(event.target.value)}
      onScroll={(event) => {
        if (preview.current) {
          preview.current.scrollTop = event.currentTarget.scrollTop;
          preview.current.scrollLeft = event.currentTarget.scrollLeft;
        }
      }}
      onKeyDown={(event) => {
        if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
          event.preventDefault(); onRun();
        }
      }} />
  </div>;
}
