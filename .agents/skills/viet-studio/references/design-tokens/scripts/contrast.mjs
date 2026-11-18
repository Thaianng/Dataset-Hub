#!/usr/bin/env node
// Contrast check for a token file. Node 18+, no dependencies.
//
//   node contrast.mjs tokens.css                 check every scope in the file
//   node contrast.mjs themes/fjord.css --stamp   also rewrite the ratio comment in the file
//   node contrast.mjs theme.css --base tokens.css   theme only overrides some tokens
//   node contrast.mjs --pair "#14181b" "oklch(97% 0.01 230)"   one-off pair
//
// It reads custom properties from :root and from every dark scope
// ([data-theme="dark"], .dark, or a prefers-color-scheme: dark media block),
// resolves var() chains, converts hex / rgb() / oklch() to sRGB and prints the
// WCAG 2 ratio for each text pair the token contract promises.
// Exit code 1 when a pair is under its minimum, so it can gate a build.

import { readFileSync, writeFileSync } from 'node:fs';

// [foreground, background, minimum, what the pair is used for]
const PAIRS = [
  ['--ink', '--bg', 7, 'body text on the page'],
  ['--ink', '--surface', 7, 'body text on panels'],
  ['--ink', '--sunken', 4.5, 'text in wells and code blocks'],
  ['--ink-2', '--bg', 4.5, 'secondary text'],
  ['--ink-2', '--surface', 4.5, 'secondary text on panels'],
  ['--ink-3', '--bg', 4.5, 'captions and meta'],
  ['--ink-3', '--surface', 4.5, 'captions on panels'],
  ['--ink-3', '--sunken', 4.5, 'captions in wells'],
  ['--accent-ink', '--accent', 4.5, 'label on the primary button'],
  ['--accent-ink', '--accent-hover', 4.5, 'label on the hovered button'],
  ['--accent', '--bg', 3, 'accent as a control or large text'],
  ['--link', '--bg', 4.5, 'link text'],
  ['--link', '--surface', 4.5, 'link text on panels'],
  ['--ink', '--accent-soft', 4.5, 'text on a selected row or tint'],
  ['--line-strong', '--bg', 3, 'input borders'],
  ['--line-strong', '--surface', 3, 'input borders on panels'],
  ['--focus', '--bg', 3, 'focus ring'],
  ['--focus', '--surface', 3, 'focus ring on panels'],
  ['--ok', '--bg', 4.5, 'success text'],
  ['--warn', '--bg', 4.5, 'warning text'],
  ['--err', '--bg', 4.5, 'error text'],
  ['--ink', '--ok-soft', 4.5, 'text on a success tint'],
  ['--ink', '--warn-soft', 4.5, 'text on a warning tint'],
  ['--ink', '--err-soft', 4.5, 'text on an error tint'],
];

// ---------- colour maths ----------

function parseColor(raw) {
  const s = raw.trim().toLowerCase();
  let m;
  if ((m = s.match(/^#([0-9a-f]{3,8})$/))) {
    let h = m[1];
    if (h.length === 3 || h.length === 4) h = [...h].map((c) => c + c).join('');
    if (h.length !== 6 && h.length !== 8) return null;
    return { rgb: [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255), gamut: true };
  }
  if ((m = s.match(/^rgba?\(([^)]+)\)$/))) {
    const p = m[1].split(/[\s,/]+/).filter(Boolean).slice(0, 3);
    if (p.length < 3) return null;
    return { rgb: p.map((v) => (v.endsWith('%') ? parseFloat(v) / 100 : parseFloat(v) / 255)), gamut: true };
  }
  if ((m = s.match(/^oklch\(([^)]+)\)$/))) {
    const p = m[1].split('/')[0].trim().split(/\s+/);
    if (p.length < 3) return null;
    const L = p[0].endsWith('%') ? parseFloat(p[0]) / 100 : parseFloat(p[0]);
    const C = p[1] === 'none' ? 0 : p[1].endsWith('%') ? (parseFloat(p[1]) / 100) * 0.4 : parseFloat(p[1]);
    const H = p[2] === 'none' ? 0 : parseFloat(p[2]);
    if ([L, C, H].some(Number.isNaN)) return null;
    return oklchToSrgb(L, C, H);
  }
  if (s === 'white') return { rgb: [1, 1, 1], gamut: true };
  if (s === 'black') return { rgb: [0, 0, 0], gamut: true };
  return null;
}

function oklchToSrgb(L, C, H) {
  const a = C * Math.cos((H * Math.PI) / 180);
  const b = C * Math.sin((H * Math.PI) / 180);
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const lin = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  const gamut = lin.every((v) => v >= -0.002 && v <= 1.002);
  const enc = (v) => {
    const c = Math.min(1, Math.max(0, v));
    return c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055;
  };
  return { rgb: lin.map(enc), gamut };
}

function luminance([r, g, b]) {
  const f = (v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

function ratio(fg, bg) {
  const a = luminance(fg.rgb);
  const b = luminance(bg.rgb);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

const toHex = (c) => '#' + c.rgb.map((v) => Math.round(Math.min(1, Math.max(0, v)) * 255).toString(16).padStart(2, '0')).join('');

// ---------- css reading ----------

function readScopes(css) {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const scopes = [];
  const walk = (src, darkMedia) => {
    let i = 0;
    while (i < src.length) {
      const open = src.indexOf('{', i);
      if (open === -1) break;
      let depth = 1;
      let j = open + 1;
      while (j < src.length && depth > 0) {
        if (src[j] === '{') depth++;
        else if (src[j] === '}') depth--;
        j++;
      }
      const selector = src.slice(i, open).trim();
      const body = src.slice(open + 1, j - 1);
      if (selector.startsWith('@media') || selector.startsWith('@layer') || selector.startsWith('@supports')) {
        walk(body, darkMedia || /prefers-color-scheme:\s*dark/.test(selector));
      } else if (!selector.startsWith('@')) {
        const vars = {};
        for (const d of body.split(';')) {
          const k = d.indexOf(':');
          if (k === -1) continue;
          const name = d.slice(0, k).trim();
          if (name.startsWith('--')) vars[name] = d.slice(k + 1).trim();
        }
        if (Object.keys(vars).length) {
          const dark = darkMedia || /data-(theme|mode)=["']?dark|\.dark\b/.test(selector);
          scopes.push({ selector: (darkMedia ? '@media dark ' : '') + selector.replace(/\s+/g, ' '), vars, dark });
        }
      }
      i = j;
    }
  };
  walk(text, false);
  return scopes;
}

function resolve(name, vars, seen = new Set()) {
  let v = vars[name];
  if (v === undefined || seen.has(name)) return null;
  seen.add(name);
  for (let guard = 0; guard < 20 && v.includes('var('); guard++) {
    v = v.replace(/var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*(?:\([^()]*\))?[^()]*))?\)/, (_, ref, fb) => {
      const r = resolve(ref, vars, new Set(seen));
      return r ?? (fb ? fb.trim() : 'invalid');
    });
  }
  return v;
}

// ---------- run ----------

const args = process.argv.slice(2);
if (args[0] === '--pair') {
  const fg = parseColor(args[1] ?? '');
  const bg = parseColor(args[2] ?? '');
  if (!fg || !bg) {
    console.error('Could not read both colours. Use hex, rgb() or oklch().');
    process.exit(2);
  }
  console.log(`${ratio(fg, bg).toFixed(2)}:1  (${toHex(fg)} on ${toHex(bg)})`);
  process.exit(0);
}

const baseFile = args.includes('--base') ? args[args.indexOf('--base') + 1] : null;
const file = args.find((a) => !a.startsWith('--') && a !== baseFile);
const stamp = args.includes('--stamp');
if (!file) {
  console.error('Usage: node contrast.mjs <file.css> [--base tokens.css] [--stamp]');
  process.exit(2);
}

const css = readFileSync(file, 'utf8');
const scopes = readScopes(css);
const baseVars = {};
if (baseFile) for (const s of readScopes(readFileSync(baseFile, 'utf8'))) if (!s.dark) Object.assign(baseVars, s.vars);
for (const s of scopes) if (!s.dark) Object.assign(baseVars, s.vars);

const runs = [{ label: 'default', vars: baseVars }];
const seenDark = new Set();
for (const s of scopes) {
  if (!s.dark) continue;
  const key = JSON.stringify(s.vars); // the media block and the attribute block usually repeat each other
  if (seenDark.has(key)) continue;
  seenDark.add(key);
  runs.push({ label: 'dark', vars: { ...baseVars, ...s.vars } });
}

let failed = 0;
const stampLines = [];
for (const run of runs) {
  const rows = [];
  for (const [f, b, min, use] of PAIRS) {
    const fv = resolve(f, run.vars);
    const bv = resolve(b, run.vars);
    if (!fv || !bv) continue; // the file does not define this pair
    const fc = parseColor(fv);
    const bc = parseColor(bv);
    if (!fc || !bc) {
      rows.push({ f, b, min, use, r: null, note: `unreadable (${!fc ? fv : bv})` });
      continue;
    }
    rows.push({ f, b, min, use, r: ratio(fc, bc), note: fc.gamut && bc.gamut ? '' : 'outside sRGB, clipped' });
  }
  if (!rows.length) continue;
  console.log(`\n${run.label}`);
  for (const row of rows) {
    const ok = row.r !== null && row.r >= row.min;
    if (!ok && row.r !== null) failed++;
    const r = row.r === null ? '  ?  ' : row.r.toFixed(2).padStart(5);
    console.log(`  ${ok ? 'ok  ' : row.r === null ? 'skip' : 'FAIL'} ${r}:1  min ${String(row.min).padEnd(3)}  ${(row.f + ' on ' + row.b).padEnd(30)} ${row.use}${row.note ? '  [' + row.note + ']' : ''}`);
  }
  const short = rows.filter((r) => r.r !== null).map((r) => `${r.f.slice(2)}/${r.b.slice(2)} ${r.r.toFixed(1)}`);
  stampLines.push(`   ${run.label}:`);
  for (let i = 0; i < short.length; i += 4) stampLines.push('     ' + short.slice(i, i + 4).join(', '));
}

if (stamp) {
  const block = `/* contrast:start (WCAG 2 ratios, written by scripts/contrast.mjs; re-run after any colour change)\n${stampLines.join('\n')}\n   contrast:end */`;
  const re = /\/\* contrast:start[\s\S]*?contrast:end \*\//;
  writeFileSync(file, re.test(css) ? css.replace(re, block) : css.replace(/\s*$/, '\n\n' + block + '\n'));
  console.log(`\nStamped ${file}`);
}

console.log(failed ? `\n${failed} pair(s) under their minimum.` : '\nAll declared pairs meet their minimum.');
process.exit(failed ? 1 : 0);
