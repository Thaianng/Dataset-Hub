import * as React from "react";
import { Menu } from "antd";

/* Tám tab xếp ngang thành một dải dài, không có thứ bậc: mắt phải
   quét hết mới tìm được mục cần. Gom thành ba cụm theo việc người
   dùng đang làm — xem dữ liệu / theo dõi thay đổi / quản trị — thì
   chỉ còn ba đích để nhắm. */

export interface SideNavItem {
  key: string;
  label: string;
  icon?: React.ReactNode;
  /** Số việc đang chờ xử lý; "!" khi không kiểm tra được. */
  badge?: number | "!" | null;
  badgeTitle?: string;
}

export interface SideNavGroup {
  title: string;
  items: SideNavItem[];
}

export function SideNav({
  groups, active, onSelect, className, ariaLabel,
}: {
  groups: SideNavGroup[];
  active: string;
  onSelect: (key: string) => void;
  className?: string;
  ariaLabel?: string;
}): React.JSX.Element {
  return <Menu mode="inline" aria-label={ariaLabel} className={className}
    selectedKeys={[active]} onClick={({ key }) => onSelect(key)}
    style={{ width: "var(--spacing-sidebar)", borderInlineEnd: 0 }}
    items={groups.map((group) => ({
      key: group.title,
      type: "group",
      label: group.title,
      children: group.items.map((item) => ({
        key: item.key,
        icon: item.icon,
        label: (
          <span className="dataset-side-nav-label" data-testid={`dataset-tab-${item.key}`}>
            <span>{item.label}</span>
            {item.badge ? <span className="dataset-side-nav-badge" title={item.badgeTitle}>{item.badge}</span> : null}
          </span>
        ),
      })),
    }))} />;
}
