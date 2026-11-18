#!/usr/bin/env node
// Static sweep for UI defects that can be found by reading source. No dependencies.
//
//   node ui-smells.mjs src/ styles/app.css index.html
//   node ui-smells.mjs --json src/ > smells.json
//   node ui-smells.mjs --max 50 --only transition-all,hard-coded-colour src/
//
// It reads .css .scss .sass .less .html .htm .vue .svelte .astro .jsx .tsx files and skips
// node_modules, .git, dist, build, .next, coverage, vendor and minified files.
// Every hit is a lead to verify in the rendered page, not a verdict. Exit code 1 when a
// high-severity rule fired, 2 on a usage error.

import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, extname, relative } from "node:path";

const STYLE_EXT = new Set([".css", ".scss", ".sass", ".less"]);
const MARKUP_EXT = new Set([".html", ".htm", ".vue", ".svelte", ".astro", ".jsx", ".tsx"]);
const SKIP_DIRS = new Set(["node_modules", ".git", "dist", "build", ".next", "coverage", "vendor", ".cache"]);
const COLOUR = /#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b|\b(?:rgba?|hsla?|oklch|oklab|lch|lab)\(/;

// Line rules. where: "style" (stylesheets and <style> blocks), "markup", or "any".
const LINE_RULES = [
  { id: "transition-all", level: "high", where: "any",
    test: (l) => /transition(?:-property)?\s*:\s*all\b/.test(l) || /["'`\s]transition-all[\s"'`]/.test(l),
    why: "animates every property that changes, including layout; list the properties" },
  { id: "layout-animation", level: "medium", where: "style",
    test: (l) => /transition(?:-property)?\s*:[^;]*(?<![-\w])(?:width|height|top|left|right|bottom|margin|padding)\b/.test(l),
    why: "transitions a layout property; prefer transform or opacity" },
  { id: "hard-coded-colour", level: "medium", where: "style",
    test: (l) => {
      // Look at each "property: value" on the line; token definitions (--x, $x, @x) are where literals belong.
      const cleaned = l.replace(/url\([^)]*\)/g, "").replace(/var\([^()]*(?:\([^()]*\)[^()]*)*\)/g, "");
      for (const m of cleaned.matchAll(/(^|[\s;{])([$@]?[\w-]+)\s*:\s*([^;{}]+)/g)) {
        if (/^(?:--|\$|@)/.test(m[2])) continue;
        if (COLOUR.test(m[3])) return true;
      }
      return false;
    },
    why: "colour literal outside a custom property; will not follow the theme" },
  { id: "hard-coded-colour", level: "medium", where: "markup",
    test: (l) => /-\[#[0-9a-fA-F]{3,8}\]/.test(l) || /\b(?:color|background(?:Color)?|borderColor)\s*:\s*["']?#[0-9a-fA-F]{3,8}/.test(l),
    why: "colour literal in a class or inline style; will not follow the theme" },
  { id: "outline-removed", level: "high", where: "any",
    test: (l) => /outline\s*:\s*(?:none|0)\b/.test(l) || /["'`\s]outline-none[\s"'`]/.test(l),
    why: "focus outline removed; confirm a visible :focus-visible style replaces it" },
  { id: "zoom-disabled", level: "high", where: "markup",
    test: (l) => /user-scalable\s*=\s*(?:no|0)/i.test(l) || /maximum-scale\s*=\s*1(?:\.0)?\b/i.test(l),
    why: "pinch zoom disabled; fix input font size instead" },
  { id: "vh-unit", level: "medium", where: "any",
    test: (l) => /(?<![\w.])100vh\b/.test(l) || /["'`\s](?:min-)?h-screen[\s"'`]/.test(l),
    why: "100vh ignores mobile browser chrome; use dvh for app shells, svh for heroes" },
  { id: "vw-width", level: "medium", where: "style",
    test: (l) => /(?:^|[\s;{])(?:min-)?width\s*:\s*100vw\b/.test(l),
    why: "100vw includes the scrollbar and causes horizontal scroll; use 100%" },
  { id: "break-all", level: "low", where: "style",
    test: (l) => /word-break\s*:\s*break-all/.test(l),
    why: "breaks inside ordinary words; overflow-wrap: anywhere breaks only when needed" },
  { id: "small-text", level: "medium", where: "style",
    test: (l) => { const m = l.match(/font-size\s*:\s*(\d+(?:\.\d+)?)px/); return !!m && parseFloat(m[1]) < 12; },
    why: "text under 12px" },
  { id: "positive-tabindex", level: "medium", where: "markup",
    test: (l) => /tabindex\s*=\s*["'{]?\s*[1-9]/i.test(l),
    why: "positive tabindex overrides the natural focus order" },
  { id: "clickable-div", level: "high", where: "markup",
    test: (l) => /<(?:div|span|li|td)\b[^>]*\son(?:click|Click)\s*=/.test(l) && !/\srole\s*=/.test(l),
    why: "click handler on a non-interactive element; not focusable or announced. Use a button or link" },
  { id: "infinite-animation", level: "low", where: "style",
    test: (l) => /animation(?:-iteration-count)?\s*:[^;]*\binfinite\b/.test(l),
    why: "loop runs forever; needs a reduced-motion path and should stop off screen" },
  { id: "high-z-index", level: "low", where: "style",
    test: (l) => { const m = l.match(/z-index\s*:\s*(\d+)/); return !!m && parseInt(m[1], 10) >= 1000; },
    why: "magic z-index; use the project's layer scale" },
];

function walk(target, out) {
  let st;
  try { st = statSync(target); } catch { console.error(`not found: ${target}`); return; }
  if (st.isDirectory()) {
    for (const name of readdirSync(target)) {
      if (SKIP_DIRS.has(name)) continue;
      walk(join(target, name), out);
    }
  } else if (st.isFile()) {
    const ext = extname(target).toLowerCase();
    if (!STYLE_EXT.has(ext) && !MARKUP_EXT.has(ext)) return;
    if (/\.min\./.test(target) || st.size > 1_000_000) return;
    out.push(target);
  }
}

// Blank out /* */ comments but keep line breaks so line numbers stay true.
const stripBlockComments = (text) => text.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "));
const lineOf = (text, index) => text.slice(0, index).split("\n").length;

function scanFile(path, findings, project) {
  const ext = extname(path).toLowerCase();
  const isStyle = STYLE_EXT.has(ext);
  const raw = readFileSync(path, "utf8");
  const text = stripBlockComments(raw);
  const lines = text.split("\n");
  const add = (id, level, line, why, excerpt) =>
    findings.push({ id, level, file: path, line, why, excerpt: (excerpt ?? lines[line - 1] ?? "").trim().slice(0, 140) });

  if (/@keyframes|animation\s*:|transition\s*:|animate-|transition-/.test(text)) project.hasMotion = true;
  if (/prefers-reduced-motion|motion-reduce|motion-safe|useReducedMotion/.test(text)) project.hasReducedMotion = true;
  if (/:focus-visible|focus-visible:/.test(text)) project.hasFocusVisible = true;
  project.important += (text.match(/!important/g) || []).length;

  let inStyleBlock = false;
  lines.forEach((line, i) => {
    if (!isStyle) {
      if (/<style\b/i.test(line)) inStyleBlock = true;
    }
    const styleContext = isStyle || inStyleBlock;
    for (const rule of LINE_RULES) {
      if (rule.where === "style" && !styleContext) continue;
      if (rule.where === "markup" && (isStyle || inStyleBlock)) continue;
      if (rule.test(line)) add(rule.id, rule.level, i + 1, rule.why);
    }
    if (!isStyle && /<\/style>/i.test(line)) inStyleBlock = false;
  });

  for (const m of text.matchAll(/@font-face\s*\{[^}]*\}/g)) {
    if (!/font-display\s*:/.test(m[0])) add("font-display-missing", "medium", lineOf(text, m.index), "@font-face without font-display; text may stay invisible while the font loads", "@font-face { ... }");
  }

  if (!isStyle) {
    for (const m of text.matchAll(/<img\b[^>]*>/gi)) {
      const tag = m[0], line = lineOf(text, m.index), short = tag.replace(/\s+/g, " ");
      if (/\{\s*\.\.\./.test(tag)) continue;                      // props spread in; cannot tell
      if (!/\salt\s*=/.test(tag)) add("img-no-alt", "high", line, 'image without alt; use alt="" when decorative', short);
      if (!(/\swidth\s*=/.test(tag) && /\sheight\s*=/.test(tag)) && !/aspect-/.test(tag))
        add("img-no-dimensions", "medium", line, "image without width and height; reserves no space and shifts layout", short);
    }
    if (/\.html?$/.test(ext) || ext === ".astro") {
      const html = text.match(/<html\b[^>]*>/i);
      if (html && !/\slang\s*=/.test(html[0])) add("html-no-lang", "high", lineOf(text, html.index), "html element without lang", html[0]);
      if (/<head\b/i.test(text) && !/<meta[^>]+name\s*=\s*["']viewport["']/i.test(text))
        add("viewport-meta-missing", "medium", lineOf(text, text.search(/<head\b/i)), "no viewport meta; the page renders at desktop width on phones", "<head>");
    }
  }
}

function main(argv) {
  const opts = { json: false, max: 20, only: null };
  const targets = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--json") opts.json = true;
    else if (a === "--max") opts.max = parseInt(argv[++i], 10);
    else if (a === "--only") opts.only = new Set(argv[++i].split(","));
    else if (a === "--help" || a === "-h") { console.log("usage: node ui-smells.mjs [--json] [--max N] [--only id,id] <file or dir> ..."); return 0; }
    else targets.push(a);
  }
  if (targets.length === 0) { console.error("usage: node ui-smells.mjs [--json] [--max N] [--only id,id] <file or dir> ..."); return 2; }

  const files = [];
  for (const t of targets) walk(t, files);
  if (files.length === 0) { console.error("no stylesheet or markup files found in the given paths"); return 2; }
  let findings = [];
  const project = { hasMotion: false, hasReducedMotion: false, hasFocusVisible: false, important: 0 };
  for (const f of files) scanFile(f, findings, project);

  if (project.hasMotion && !project.hasReducedMotion)
    findings.push({ id: "reduced-motion-missing", level: "high", file: "(project)", line: 0, why: "animations exist but nothing mentions prefers-reduced-motion", excerpt: "" });
  if (project.hasFocusVisible) for (const f of findings) if (f.id === "outline-removed") f.level = "medium";
  if (project.important > 10)
    findings.push({ id: "important-overuse", level: "low", file: "(project)", line: 0, why: `${project.important} uses of !important; specificity is being fought, not designed`, excerpt: "" });
  if (opts.only) findings = findings.filter((f) => opts.only.has(f.id));

  const anyHigh = findings.some((f) => f.level === "high");
  if (opts.json) { console.log(JSON.stringify({ files: files.length, findings }, null, 2)); return anyHigh ? 1 : 0; }

  const order = { high: 0, medium: 1, low: 2 };
  const groups = new Map();
  for (const f of findings) {
    const key = `${f.level}|${f.id}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(f);
  }
  const keys = [...groups.keys()].sort((a, b) => order[a.split("|")[0]] - order[b.split("|")[0]] || groups.get(b).length - groups.get(a).length);
  console.log(`scanned ${files.length} file(s), ${findings.length} lead(s)`);
  for (const key of keys) {
    const list = groups.get(key);
    const [level, id] = key.split("|");
    console.log(`\n[${level}] ${id} (${list.length}): ${list[0].why}`);
    for (const f of list.slice(0, opts.max)) {
      const where = f.line ? `${relative(process.cwd(), f.file) || f.file}:${f.line}` : f.file;
      console.log(`  ${where}${f.excerpt ? "  " + f.excerpt : ""}`);
    }
    if (list.length > opts.max) console.log(`  ... ${list.length - opts.max} more (raise --max)`);
  }
  if (findings.length === 0) console.log("nothing flagged; this does not mean the UI is fine, only that these patterns are absent");
  return anyHigh ? 1 : 0;
}

process.exit(main(process.argv.slice(2)));
