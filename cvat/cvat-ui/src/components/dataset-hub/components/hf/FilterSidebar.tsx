import { formatMessage, translate } from "i18n";
import { useEffect, useMemo, useState } from "react";
import { Icon, type IconName } from "./icons";

/* Sidebar lọc kiểu Hugging Face.

   HF xếp bộ lọc thành cột trái với các nhóm có tiêu đề, mỗi lựa chọn là một
   dòng bấm được — không phải popover. Khác biệt quan trọng so với thanh
   ngang trước đây: các lựa chọn hiện sẵn nên thấy được ngay có gì để lọc,
   không phải mở từng menu ra dò.

   Nhóm dài (Task ~40 mục) vẫn phải gập, nếu không sidebar dài hơn cả danh
   sách dataset — đúng cái lỗi đã gặp ở bản trước. */

export interface FilterOption {
  key: string;
  label: string;
  icon?: IconName;
  color?: string;
  hint?: string;
}

export interface FilterGroup {
  id: string;
  label: string;
  options: FilterOption[];
  mode: "multi" | "single";
  selected: string[];
  onToggle: (key: string) => void;
  searchable?: boolean;
  groupBy?: Record<string, string>;
  hint?: string;
}

/* Số mục hiện sẵn trước khi phải bấm "xem thêm". 6 vừa đủ để thấy nhóm có
   gì mà không đẩy các nhóm dưới ra khỏi màn. */
const PREVIEW = 6;

function Group({ group, defaultOpen }: { group: FilterGroup; defaultOpen: boolean }): React.JSX.Element {
  // Mở sẵn tất cả 9 nhóm làm sidebar cao 1620px trong khi danh sách chỉ
  // 585px — phải cuộn mới hết bộ lọc, đúng lỗi của sidebar cũ. HF chỉ mở
  // nhóm đầu; nhóm nào đang lọc thì tự mở để bộ lọc không chạy ngầm.
  const [open, setOpen] = useState(defaultOpen || group.selected.length > 0);
  const [expanded, setExpanded] = useState(false);
  const [q, setQ] = useState("");

  const visible = useMemo(() => {
    if (!q) return group.options;
    const needle = q.toLowerCase().replace(/[-_]/g, " ");
    return group.options.filter((o) => `${o.label} ${o.key}`.toLowerCase().replace(/[-_]/g, " ").includes(needle));
  }, [group.options, q]);

  // Mục đang chọn luôn nằm trong phần hiện sẵn, kể cả khi nó đứng thứ 30 —
  // nếu không sẽ có bộ lọc đang bật mà cuộn mãi không thấy.
  const shown = useMemo(() => {
    if (expanded || q) return visible;
    const picked = visible.filter((o) => group.selected.includes(o.key));
    const rest = visible.filter((o) => !group.selected.includes(o.key));
    return [...picked, ...rest].slice(0, Math.max(PREVIEW, picked.length));
  }, [visible, expanded, q, group.selected]);

  const hidden = visible.length - shown.length;

  return (
    <section className="fs-group">
      <h3>
        <button type="button" data-testid={`filter-group-${group.id}`} onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {group.label}
          {group.selected.length > 0 && <span className="fs-count">{group.selected.length}</span>}
          <span className={`fs-caret${open ? " on" : ""}`} aria-hidden="true">
            <Icon name="chevron-down" />
          </span>
        </button>
      </h3>

      {open && (
        <>
          {group.searchable && group.options.length > PREVIEW && (
            <label className="fs-search">
              <Icon name="search" />
              <input
                data-testid={`filter-search-${group.id}`}
                aria-label={formatMessage("Tìm {0}", [String(group.label.toLowerCase())])}
                placeholder={formatMessage("Tìm {0}", [String(group.label.toLowerCase())])}
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </label>
          )}

          <div className="fs-options">
            {shown.map((o) => {
              const on = group.selected.includes(o.key);
              return (
                <button
                  type="button"
                  key={o.key}
                  data-testid={`filter-${group.id}-${o.key}`}
                  className={`fs-option${on ? " on" : ""}`}
                  onClick={() => group.onToggle(o.key)}
                  title={o.hint}
                  aria-pressed={on}
                >
                  {o.icon && <Icon name={o.icon} color={o.color} />}
                  <span className="fs-option-label">{o.label}</span>
                  {on && (
                    <span className="fs-check" aria-hidden="true">
                      <Icon name="check" />
                    </span>
                  )}
                </button>
              );
            })}
            {shown.length === 0 && <p className="fs-empty">{translate("Không có mục nào khớp.")}</p>}
          </div>

          {hidden > 0 && (
            <button type="button" className="fs-more" data-testid={`filter-expand-${group.id}`} onClick={() => setExpanded(true)}>{`${translate("Xem thêm")} `}{hidden}
            </button>
          )}
          {expanded && !q && visible.length > PREVIEW && (
            <button type="button" className="fs-more" data-testid={`filter-collapse-${group.id}`} onClick={() => setExpanded(false)}>{translate("Thu gọn")}</button>
          )}
        </>
      )}
    </section>
  );
}

export default function FilterSidebar({
  groups,
  activeCount,
  onClear,
}: {
  groups: FilterGroup[];
  activeCount: number;
  onClear: () => void;
}): React.JSX.Element {
  // Trên màn hẹp sidebar nằm TRÊN danh sách, nên hai nhóm mở sẵn đẩy
  // dataset đầu tiên xuống dưới nếp gấp — người dùng mở trang để xem
  // dataset trước, lọc sau. Gập hết ở mobile.
  const [narrow, setNarrow] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(max-width: 900px)").matches,
  );

  useEffect(() => {
    const mq = window.matchMedia("(max-width: 900px)");
    const onChange = (e: MediaQueryListEvent): void => setNarrow(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  // Ở mobile toàn bộ sidebar gập vào một nút: kể cả khi mọi nhóm đã gập,
  // 9 tiêu đề vẫn chiếm 433px và đẩy dataset đầu tiên xuống 654px — sát
  // mép màn 812px, và rơi hẳn khỏi màn trên máy nhỏ hơn.
  const [sheetOpen, setSheetOpen] = useState(false);
  const collapsed = narrow && !sheetOpen;

  return (
    <aside className={`fs${narrow ? " fs-narrow" : ""}`} aria-label={translate("Bộ lọc dataset")}>
      <div className="fs-head">
        {narrow ? (
          <button
            type="button"
            className="fs-toggle"
            data-testid="filter-toggle"
            onClick={() => setSheetOpen((v) => !v)}
            aria-expanded={sheetOpen}
          >
            <strong>{translate("Bộ lọc")}</strong>
            {activeCount > 0 && <span className="fs-count">{activeCount}</span>}
            <span className={`fs-caret${sheetOpen ? " on" : ""}`} aria-hidden="true">
              <Icon name="chevron-down" />
            </span>
          </button>
        ) : (
          <strong>{translate("Bộ lọc")}</strong>
        )}
        {activeCount > 0 && (
          <button type="button" data-testid="filter-clear" className="fs-clear" onClick={onClear}>{`${translate("Xoá")} `}{activeCount}
          </button>
        )}
      </div>
      {!collapsed &&
        groups.map((g, i) => (
          <Group key={g.id} group={g} defaultOpen={!narrow && i < 2} />
        ))}
    </aside>
  );
}
