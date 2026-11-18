#!/usr/bin/env node
// Find design-token drift: values written by hand where a token should be used.
// Node 18+, no dependencies. Reads files, changes nothing.
//
//   node find-drift.mjs src                        scan a folder
//   node find-drift.mjs src app --tokens src/styles/tokens.css
//   node find-drift.mjs src --scale 4,8,12,16,24,32,48,72 --json
//
// --tokens <file>   file (or comma-separated files) where literals are allowed; repeatable.
//                   Without it, files named tokens.*, theme.*, variables.* and tailwind.config.* are skipped.
// --scale <list>    the project's spacing steps in px (default 0,1,2,4,8,12,16,24,32,48,72,96,128,
//                   which is the scale in assets/tokens.css; pass your own if the project's differs)
// --json            machine-readable output
// --max <n>         examples to print per category (default 8)
//
// The score is hits per 100 lines of scanned source. As a rough reading:
// under 0.5 healthy, 0.5 to 2 drifting, over 2 the token for that category is missing or unused.

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, extname, basename, relative } from 'node:path';

const argv = process.argv.slice(2);
const opt = { roots: [], tokens: [], scale: null, json: false, max: 8 };
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a === '--tokens') opt.tokens.push(...argv[++i].split(','));
  else if (a === '--scale') opt.scale = argv[++i].split(',').map(Number);
  else if (a === '--json') opt.json = true;
  else if (a === '--max') opt.max = Number(argv[++i]);
  else opt.roots.push(a);
}
if (!opt.roots.length) {
  console.error('Usage: node find-drift.mjs <dir> [more dirs] [--tokens file] [--scale 4,8,12,...] [--json]');
  process.exit(2);
}
const SCALE = new Set(opt.scale ?? [0, 1, 2, 4, 8, 12, 16, 24, 32, 48, 72, 96, 128]);
const EXT = new Set(['.css', '.scss', '.less', '.html', '.htm', '.js', '.jsx', '.ts', '.tsx', '.vue', '.svelte', '.astro', '.mdx']);
const SKIP_DIR = new Set(['node_modules', '.git', 'dist', 'build', 'out', '.next', '.nuxt', '.svelte-kit', 'coverage', 'vendor', '.cache']);
const TOKEN_NAME = /^(tokens?|theme|themes|variables|design-tokens|colors?|palette)\.|^tailwind\.config\./i;
const tokenFiles = new Set(opt.tokens.map((t) => t.replace(/\\/g, '/')));

const files = [];
function walk(p) {
  let st;
  try { st = statSync(p); } catch { return; }
  if (st.isDirectory()) {
    if (SKIP_DIR.has(basename(p))) return;
    for (const e of readdirSync(p)) walk(join(p, e));
  } else if (EXT.has(extname(p)) && st.size < 1_500_000) files.push(p);
}
opt.roots.forEach(walk);

const isTokenFile = (f) => {
  const rel = f.replace(/\\/g, '/');
  if ([...tokenFiles].some((t) => rel.endsWith(t))) return true;
  return !tokenFiles.size && (TOKEN_NAME.test(basename(f)) || /\/(tokens|themes?)\//.test(rel));
};

// Each rule: id, what it means, a regex with the g flag, and an optional filter on the match.
const TW_STOCK = '(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)';
const RULES = [
  { id: 'colour-literal', why: 'hex, rgb(), hsl() or oklch() written outside the token file',
    re: /#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b|\b(?:rgba?|hsla?|oklch|oklab|lab|lch)\(\s*[\d.][^()]*\)/g,
    keep: (m, line) => !/(&#|href=|url\(|id=|xmlns|#\{|\/\/ *#|issue|#[0-9a-fA-F]+[-/])/.test(line) || /(color|background|fill|stroke|border|shadow)/i.test(line) },
  { id: 'tailwind-arbitrary', why: 'arbitrary Tailwind value that bypasses the theme, such as p-[13px] or text-[#123456]',
    re: /\b(?:[a-z]+:)*-?(?:p[xytrbl]?|m[xytrbl]?|gap(?:-[xy])?|space-[xy]|w|h|min-w|min-h|max-w|max-h|size|inset|top|right|bottom|left|text|leading|tracking|rounded(?:-[a-z]+)?|bg|border|ring|shadow|fill|stroke|from|to|via|z|duration|font)-\[[^\]\s]+\]/g,
    keep: (m) => !/\[(?:var\(|--|calc\(|theme\(|length:var|color:var)/.test(m) },
  { id: 'tailwind-stock-colour', why: 'stock Tailwind palette class (bg-indigo-500 and the like) instead of a semantic colour',
    re: new RegExp(`\\b(?:[a-z-]+:)*(?:bg|text|border|ring|from|to|via|fill|stroke|outline|decoration|divide|placeholder|shadow|accent|caret)-${TW_STOCK}-(?:50|[1-9]00|950)(?:\\/\\d+)?\\b`, 'g') },
  { id: 'spacing-off-scale', why: 'padding, margin or gap in px or rem that is not a step of the spacing scale',
    re: /(?:^|[\s;{"'(])(?:padding|margin|gap|row-gap|column-gap|inset|top|right|bottom|left)(?:-[a-z-]+)?\s*:\s*([^;{}"']+)/gi,
    keep: (m, line, g) => offScale(g[1]) },
  { id: 'font-size-literal', why: 'font-size written as a number instead of a type token',
    re: /font-size\s*:\s*(?!\s|var\(|inherit|clamp\(\s*var|1em\b|100%)[^;}"']+|fontSize\s*:\s*["']?\d/g },
  { id: 'font-family-literal', why: 'font-family written outside the token file',
    re: /font-family\s*:\s*(?!\s|var\(|inherit)[^;}"']+|fontFamily\s*:\s*["'`]/g },
  { id: 'radius-literal', why: 'border-radius written as a number instead of a radius token',
    re: /border(?:-[a-z]+){0,2}-radius\s*:\s*(?!\s|var\(|inherit|0\b|50%|100%|9999?px)[^;}"']+|borderRadius\s*:\s*\d/g },
  { id: 'shadow-literal', why: 'box-shadow written out instead of an elevation token',
    re: /box-shadow\s*:\s*(?!\s|var\(|none|inherit)[^;}"']+|boxShadow\s*:\s*["'`]\s*\d/g },
  { id: 'z-index-literal', why: 'bare z-index number instead of a named level',
    re: /z-index\s*:\s*(?!\s|var\(|auto|inherit|-?1\b|0\b|1\b)-?\d+|zIndex\s*:\s*\d{2,}/g },
  { id: 'primitive-reference', why: 'a raw ramp step such as var(--neutral-700) used in a component; read a semantic token instead',
    re: /var\(\s*--[a-z]+(?:-[a-z]+)?-\d{2,4}\s*[,)]/g },
  { id: 'motion-literal', why: 'duration or easing written out instead of a motion token',
    re: /(?:transition|animation)(?:-duration|-timing-function)?\s*:\s*(?!\s|var\(|none|inherit)[^;}"']*?(?:\d+m?s\b|cubic-bezier\()[^;}"']*/g,
    keep: (m) => !/var\(--(?:dur|ease|motion|duration|easing)/.test(m) },
];

function offScale(value) {
  if (/var\(|calc\(|clamp\(|env\(|%|auto|inherit|v[wh]\b|ch\b|em\b(?!\w)/.test(value) && !/\d(px|rem)/.test(value)) return false;
  const nums = [...value.matchAll(/(-?\d*\.?\d+)(px|rem)\b/g)];
  if (!nums.length) return false;
  return nums.some(([, n, unit]) => {
    const px = Math.abs(parseFloat(n)) * (unit === 'rem' ? 16 : 1);
    return !SCALE.has(Math.round(px * 100) / 100);
  });
}

const totals = Object.fromEntries(RULES.map((r) => [r.id, { count: 0, examples: [], files: new Map() }]));
let sloc = 0;
let skipped = 0;

for (const f of files) {
  if (isTokenFile(f)) { skipped++; continue; }
  const text = readFileSync(f, 'utf8');
  const lines = text.split('\n');
  sloc += lines.filter((l) => l.trim()).length;
  let inBlockComment = false;
  lines.forEach((line, idx) => {
    // skip comments and custom-property definitions (a local --x: 12px is a token, not drift)
    let l = line;
    if (inBlockComment) { if (l.includes('*/')) { inBlockComment = false; l = l.slice(l.indexOf('*/') + 2); } else return; }
    l = l.replace(/\/\*.*?\*\//g, '');
    if (l.includes('/*')) { inBlockComment = true; l = l.slice(0, l.indexOf('/*')); }
    if (/^\s*(\/\/|\*|<!--)/.test(l) || /^\s*--[\w-]+\s*:/.test(l)) return;
    if (/drift-ok/.test(line)) return; // an explained one-off: add a "drift-ok: reason" comment on the line
    for (const rule of RULES) {
      rule.re.lastIndex = 0;
      let m;
      while ((m = rule.re.exec(l))) {
        if (rule.keep && !rule.keep(m[0], l, m)) continue;
        const t = totals[rule.id];
        t.count++;
        t.files.set(f, (t.files.get(f) ?? 0) + 1);
        if (t.examples.length < opt.max) t.examples.push(`${relative(process.cwd(), f)}:${idx + 1}  ${m[0].trim().slice(0, 90)}`);
      }
    }
  });
}

const per100 = (n) => (sloc ? Math.round((n / sloc) * 1000) / 10 : 0);
const reading = (s) => (s < 0.5 ? 'healthy' : s <= 2 ? 'drifting' : 'systemic');

if (opt.json) {
  console.log(JSON.stringify({
    files: files.length - skipped, tokenFilesSkipped: skipped, lines: sloc,
    categories: Object.fromEntries(RULES.map((r) => {
      const t = totals[r.id];
      return [r.id, { count: t.count, per100: per100(t.count), reading: reading(per100(t.count)),
        worstFiles: [...t.files].sort((a, b) => b[1] - a[1]).slice(0, 5).map(([f, n]) => ({ file: relative(process.cwd(), f), hits: n })) }];
    })),
  }, null, 2));
} else {
  console.log(`Scanned ${files.length - skipped} files, ${sloc} non-blank lines. Skipped ${skipped} token file(s).\n`);
  console.log('category'.padEnd(24) + 'hits'.padStart(6) + '  per 100 lines  reading');
  for (const r of RULES) {
    const t = totals[r.id];
    const s = per100(t.count);
    console.log(r.id.padEnd(24) + String(t.count).padStart(6) + String(s).padStart(15) + '  ' + (t.count ? reading(s) : 'clean'));
  }
  for (const r of RULES) {
    const t = totals[r.id];
    if (!t.count) continue;
    console.log(`\n${r.id}: ${r.why}`);
    const worst = [...t.files].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([f, n]) => `${relative(process.cwd(), f)} (${n})`);
    console.log(`  most hits: ${worst.join(', ')}`);
    for (const e of t.examples) console.log('  ' + e);
    if (t.count > t.examples.length) console.log(`  ... and ${t.count - t.examples.length} more`);
  }
  console.log('\nEvery hit is a candidate, not a verdict. A real one-off keeps its value with a "drift-ok: reason" comment on the same line.');
}
const any = RULES.some((r) => totals[r.id].count);
process.exit(any ? 1 : 0);
