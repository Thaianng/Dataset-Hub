import { formatMessage, translate } from "i18n";
import {
  useEffect, useMemo, useRef, useState,
} from "react";
import type { CSSProperties, JSX } from "react";
import { Button, Switch, Typography } from "antd";
import { CaretRightOutlined } from "@ant-design/icons";
import { NO_SELECTION, reveal } from "../InferCanvas";
import type { Selection } from "../InferCanvas";
import { categoryColor } from "./labelColors";
import type { LabelObject } from "./labelObjects";
import {
  branches, inferSchema, kiePointer, leaves, schemaTree, storedSchema, valueTree, type KieNode,
} from "./kie";

const SCHEMA_KEY = "dh-kie-schema";

function remembered(): boolean {
  try { return localStorage.getItem(SCHEMA_KEY) === "1"; } catch { return false; }
}
function remember(value: boolean): void {
  try { localStorage.setItem(SCHEMA_KEY, value ? "1" : "0"); } catch { /* Chỉ mất phần ghi nhớ. */ }
}

function summary(node: KieNode): string | null {
  if (node.type === "table") return formatMessage("{0} hàng", [String(node.rows ?? 0)]);
  if (node.type === "list") return formatMessage("{0} mục", [String(node.rows ?? 0)]);
  if (node.type === "object") return formatMessage("{0} trường", [String(node.children.length)]);
  return null;
}

/** Các nút cha của một con trỏ JSON: /a/b/0/c -> /a, /a/b, /a/b/0. */
function ancestors(pointer: string): string[] {
  const parts = pointer.split("/").slice(1);
  return parts.slice(0, -1).map((_, index) => `/${parts.slice(0, index + 1).join("/")}`);
}

function Value({ node }: { node: KieNode }): JSX.Element {
  if (typeof node.value === "boolean") {
    return <code className={`hub-kie-bool ${node.value}`}>{
      String(node.value)}</code>;
  }
  if (node.empty) return <em className="hub-kie-empty">{translate("trống")}</em>;
  return <span className="hub-kie-value">{typeof node.value === "string" ? node.value :
    JSON.stringify(node.value)}</span>;
}

type Link = { numbers: Map<string, number>; located: Set<string>; elsewhere: Map<string, number>; selected: string |
   null; flash: string | null; pick: (pointer: string) => void; jump: (pointer: string) => void };

function Node({
  node, depth, collapsed, toggle, link,
}: {
  node: KieNode; depth: number; collapsed: Set<string>; toggle: (path: string) => void; link: Link;
}): JSX.Element {
  const branch = node.children.length > 0;
  const open = branch && !collapsed.has(node.path);
  const row = /^Hàng \d+$/.test(node.key) && node.type === "object";
  const preview = row && !open ? node.children.find((child) => child.value !== undefined && !child.empty)?.value :
    undefined;
  const label = summary(node);
  // Mỗi lá một số và một màu như danh sách khối; lá có vị trí trên ảnh: bấm để chọn box cùng số, cùng màu.
  // Lá nằm ở trang khác của tài liệu: bấm để nhảy sang trang đó và chọn box.
  const located = !branch && link.located.has(node.path);
  const page = !branch && !located ? link.elsewhere.get(node.path) : undefined;
  const remote = page !== undefined;
  const selected = located && link.selected === node.path;
  const interactive = branch || located || remote;
  function activate(): void {
    if (branch) toggle(node.path);
    else if (located) link.pick(node.path);
    else if (remote) link.jump(node.path);
  }
  const style = { "--depth": depth, ...(branch ? {} : { "--box-color": categoryColor(node.key) }) } as CSSProperties;
  return <li role="treeitem" aria-expanded={branch ? open : undefined} aria-selected={located ? selected : undefined}
    data-testid={`kie-node${node.path.replace(/\//g, "-")}`} data-pointer={located ? node.path : undefined}>
    <div className={`hub-kie-row${branch ? " branch" : ""}${node.empty ? " empty" : ""}${located ? " located" :
      ""}${remote ? " located remote" : ""}${selected ? " selected" : ""}${link.flash === node.path ? " flash" : ""}`}
    style={style} role={interactive ? "button" : undefined} tabIndex={interactive ? 0 : undefined}
    aria-expanded={branch ? open : undefined} onClick={interactive ? activate : undefined}
    onKeyDown={(event) => {
      if (!interactive || event.target !== event.currentTarget) return;
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); activate(); }
    }}>
      {branch ? <span className="hub-kie-caret" aria-hidden="true">
        <CaretRightOutlined rotate={open ? 90 : 0} /></span> :
        <span className={`hub-kie-number${located || remote ? " located" : ""}`} title={located ?
          translate("Có vị trí trên ảnh") : remote ? formatMessage("Có vị trí ở trang {0}", [String(page + 1)]) : undefined}>{
            link.numbers.get(node.path)}</span>}
      <span className={`hub-kie-key${row ? " row" : ""}`} title={node.key}>{node.key}</span>
      {label && <span className={`hub-kie-type ${node.type}`}>{label}</span>}
      {!branch && <Value node={node} />}
      {preview !== undefined && <span className="hub-kie-preview">{typeof preview === "string" ? preview :
        JSON.stringify(preview)}</span>}
      {remote && <span className="hub-kie-page" data-testid="kie-page-link">{`${translate("trang")} `}{page + 1}</span>}
    </div>
    {branch && open && <ul role="group">{node.children.map((child) => <Node key={child.path} node={child} depth={
      depth + 1} collapsed={collapsed} toggle={toggle} link={link} />)}</ul>}
  </li>;
}

/** Lược đồ dạng bảng Name / Type / Description; object và table lồng nhau, gập/mở theo hàng. */
export function schemaRows(nodes: KieNode[], depth: number, collapsed: Set<string>, toggle: (path: string) => void):
JSX.Element[] {
  return nodes.flatMap((node) => {
    const branch = node.children.length > 0;
    const open = branch && !collapsed.has(node.path);
    const row = <tr key={node.path}
      className={`hub-kie-srow${branch ? " branch" : ""}`} data-testid={`kie-node${node.path.replace(/\//g, "-")}`}
      onClick={branch ? () => toggle(node.path) : undefined}>
      <td className="hub-kie-name" style={{ "--depth": depth } as CSSProperties}>
        {branch ? <button type="button" className="hub-kie-caret" aria-label={open ? formatMessage("Thu gọn {0}", [String(node.key)]) :
          formatMessage("Mở rộng {0}", [String(node.key)])}
        onClick={(event) => { event.stopPropagation(); toggle(node.path); }}><CaretRightOutlined rotate={open ?
            90 : 0} /></button> :
          <span className="hub-kie-caret" />}
        <span className="hub-kie-key">{node.key}</span>
        {branch && <small>{node.children.length}</small>}
      </td>
      <td><span className={`hub-kie-type ${node.type}`}>{node.type}</span></td>
      <td className="hub-kie-desc">{node.description}</td>
    </tr>;
    return open ? [row, ...schemaRows(node.children, depth + 1, collapsed, toggle)] : [row];
  });
}

/**
 * Đáp án KIE của trang dưới dạng cây gập/mở; công tắc "Schema" đổi sang bảng Name / Type / Description.
  * objects là các box KIE đang vẽ trên canvas (kieBoxObjects): chọn trên ảnh thì cuộn tới trường, bấm trường
  * thì chọn box.
 */
export default function KieFields({
  fields, schema: stored, raw = false, objects = [], selection = NO_SELECTION, onSelect, elsewhere, onJump,
}: {
  /** raw: JSON thay cho cây đáp án, hoặc JSON schema (kie-result) thay cho bảng khi Schema bật. */
  fields: unknown; schema?: unknown; raw?: boolean; objects?: LabelObject[]; selection?: Selection; onSelect?:
  (index: number | null) => void;
  /** Trường có box ở trang khác của tài liệu (con trỏ -> chỉ số trang) và cách nhảy tới trang đó. */
  elsewhere?: Map<string, number>; onJump?: (pointer: string) => void;
}): JSX.Element {
  const [schema, setSchema] = useState(remembered);
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const [flash, setFlash] = useState<string | null>(null);
  const tree = useRef<HTMLUListElement>(null);
  const declared = useMemo(() => storedSchema(stored), [stored]);
  const fieldList = useMemo(() => declared ?? inferSchema(fields), [declared, fields]);
  const values = useMemo(() => valueTree(fields, fieldList), [fields, fieldList]);
  const nodes = useMemo(() => (schema ? schemaTree(fieldList) : values), [schema, fieldList, values]);
  const all = useMemo(() => leaves(values), [values]);
  const empty = all.filter((node) => node.empty).length;
  const paths = useMemo(() => branches(nodes), [nodes]);
  const allCollapsed = paths.length > 0 && paths.every((path) => collapsed.has(path));
  const text = useMemo(() => JSON.stringify(schema ? { fields: fieldList } : fields, null, 2), [schema, fieldList,
    fields]);
  const numbers = useMemo(() => new Map(all.map((node, index) => [node.path, index + 1])), [all]);
  const located = useMemo(() => new Set(objects.map((object) => kiePointer(object.key))), [objects]);
  const remote = elsewhere ?? new Map<string, number>();
  const placed = located.size + [...remote.keys()].filter((pointer) => !located.has(pointer)).length;
  const selectedPointer = selection.index === null ? null : kiePointer(objects[selection.index]?.key ?? "");
  useEffect(() => {
    // Chọn box trên ảnh: mở các nhánh cha, cuộn trường vào tầm nhìn và nháy sáng (như danh sách khối).
    if (selectedPointer === null || selection.from === "list" || schema) return undefined;
    const parents = ancestors(selectedPointer);
    setCollapsed((current) => (
      parents.some((path) => current.has(path)) ?
        new Set([...current].filter((path) => !parents.includes(path))) : current
    ));
    const frame = window.requestAnimationFrame(() => {
      const row = tree.current?.querySelector(`[data-pointer="${CSS.escape(selectedPointer)}"] > .hub-kie-row`);
      const panel = tree.current?.closest<HTMLElement>(".infer-side");
      if (row && panel) {
        reveal(row, panel, {
          topInset:
         panel.querySelector<HTMLElement>(":scope > .infer-inspector-head")?.offsetHeight ?? 0,
        });
      }
    });
    setFlash(selectedPointer);
    const timer = window.setTimeout(() => setFlash(null), 1200);
    return () => { window.cancelAnimationFrame(frame); window.clearTimeout(timer); };
  }, [selection.seq]);

  function toggle(path: string): void {
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path); else next.add(path);
      return next;
    });
  }
  function pick(pointer: string): void {
    if (!onSelect) return;
    const index = objects.findIndex((object) => kiePointer(object.key) === pointer);
    onSelect(selectedPointer === pointer || index < 0 ? null : index);
  }
  const link: Link = {
    numbers, located, elsewhere: remote, selected: selectedPointer, flash, pick, jump: (pointer) => onJump?.(pointer),
  };
  return <section className="hub-kie" data-testid="image-kie" aria-label={translate("Trường KIE")}>
    <div className="hub-kie-head">
      <div className="hub-kie-title"><strong>KIE</strong>
        <small data-testid="image-kie-count">{all.length}{` ${translate("trường ·")} `}{empty}{` ${translate("trống")}`}{placed > 0 ?
          formatMessage("· {0} có vị trí", [String(placed)]) : ""}{remote.size > 0 && located.size > 0 ? formatMessage("({0} ở trang này)", [String(located.size)]) :
          ""}</small>
        <Typography.Text copyable={{
          text,
          tooltips: [schema ? translate("Sao chép lược đồ") : translate("Sao chép JSON"),
            "Đã sao chép"],
        }} data-testid="image-kie-copy" /></div>
      <div className="hub-kie-actions">
        <label className="hub-kie-switch"><Switch size="small" checked={schema} data-testid="image-kie-schema"
          onChange={(value) => { setSchema(value); remember(value); setCollapsed(new Set()); }} />{translate("Schema")}</label>
        {!raw && paths.length > 0 && <Button size="small" type="text" data-testid="image-kie-fold"
          onClick={() => setCollapsed(allCollapsed ? new Set() : new Set(paths))}>{allCollapsed ? translate("Mở rộng") :
            translate("Thu gọn")}</Button>}
      </div>
    </div>
    {schema && !declared && <small className="hub-kie-note">{translate("Schema suy ra")}</small>}
    {raw ? <pre className="hub-kie-raw" data-testid="image-kie-raw">{text}</pre> :
      schema ? <table className="hub-kie-schema" aria-label={translate("Schema trường KIE")} data-testid=
        "image-kie-schema-table">
        <thead><tr><th>{translate("Trường")}</th><th>{translate("Kiểu")}</th><th>{translate("Mô tả")}</th></tr></thead>
        <tbody>{schemaRows(nodes, 0, collapsed, toggle)}</tbody>
      </table> :
        <ul role="tree" className="hub-kie-tree" ref={tree} aria-label={translate("Giá trị trường KIE")}>
          {nodes.map((node) => <Node key={node.path} node={node} depth={0} collapsed={collapsed} toggle={toggle}
            link={link} />)}
        </ul>}
  </section>;
}
