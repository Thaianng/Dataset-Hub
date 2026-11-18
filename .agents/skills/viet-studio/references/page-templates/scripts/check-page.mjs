#!/usr/bin/env node
// Structural check for a single-file HTML page built from a template.
//
//   node check-page.mjs page.html            report problems; leftovers are listed as "to replace"
//   node check-page.mjs page.html --ship     leftover sample content becomes an error
//   node check-page.mjs page.html --base assets/base.css   also compare the inlined token block
//
// Exit code 1 when any error is found. Node standard library only. It reads the
// file as text and does not open a browser, so it cannot see layout: screenshot
// the page as well.
import fs from 'node:fs';

const args = process.argv.slice(2);
const ship = args.includes('--ship');
const baseAt = args.indexOf('--base');
const basePath = baseAt > -1 ? args[baseAt + 1] : null;
const file = args.find((a, i) => !a.startsWith('--') && (baseAt < 0 || i !== baseAt + 1));
if (!file) {
  console.error('usage: node check-page.mjs page.html [--ship] [--base path/to/base.css]');
  process.exit(2);
}

const html = fs.readFileSync(file, 'utf8');
const noComments = html.replace(/<!--[\s\S]*?-->/g, '');
const css = [...noComments.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/gi)].map(m => m[1]).join('\n');
const body = noComments.replace(/<style[\s\S]*?<\/style>/gi, '').replace(/<script[\s\S]*?<\/script>/gi, '');
const text = body.replace(/<[^>]+>/g, ' ');

const errors = [], warnings = [], todo = [];
const need = (ok, msg) => { if (!ok) errors.push(msg); };
const warn = (ok, msg) => { if (!ok) warnings.push(msg); };
const count = (re, s = body) => (s.match(re) || []).length;

// 1. Document shell
need(/^\s*<!doctype html>/i.test(html), 'missing <!doctype html> on the first line');
need(/<html[^>]*\slang="[a-z-]+"/i.test(html), '<html> has no lang attribute');
need(/<meta[^>]+charset=/i.test(html), 'missing <meta charset>');
need(/<meta[^>]+name="viewport"/i.test(html), 'missing viewport meta');
const title = (html.match(/<title>([\s\S]*?)<\/title>/i) || [])[1];
need(title && title.trim().length > 3, 'missing or empty <title>');
warn(/<meta[^>]+name="description"[^>]+content="[^"]{20,}/i.test(html), 'no meta description of 20 characters or more');

// 2. Structure
need(count(/<h1[\s>]/gi) === 1, `expected exactly one <h1>, found ${count(/<h1[\s>]/gi)}`);
need(/<main[\s>]/i.test(body), 'no <main> landmark');
warn(/class="[^"]*skip-link/.test(body), 'no skip link');
const levels = [...body.matchAll(/<h([1-6])[\s>]/gi)].map(m => Number(m[1]));
levels.forEach((l, i) => { if (i && l > levels[i - 1] + 1) warnings.push(`heading level jumps from h${levels[i - 1]} to h${l}`); });

// 3. Self-contained: nothing from the network except optional Google Fonts
for (const m of noComments.matchAll(/<(?:script|link|img|iframe|video|audio|source)\b[^>]*>/gi)) {
  const u = (m[0].match(/\s(?:src|href)="((?:https?:)?\/\/[^"]+)"/i) || [])[1];
  if (u) need(/^https:\/\/fonts\.(googleapis|gstatic)\.com/.test(u), `external resource: ${u}`);
}
need(!/@import\s+url\(\s*["']?https?:/i.test(css), 'CSS @import from the network');

// 4. Theme, focus, motion
need(/prefers-color-scheme:\s*dark/.test(css), 'no dark theme (prefers-color-scheme: dark)');
need(/prefers-reduced-motion/.test(css), 'no prefers-reduced-motion rule');
need(/:focus-visible/.test(css), 'no :focus-visible style');
warn(!/outline:\s*(none|0)\s*[;}]/.test(css.replace(/\.slide:focus\s*\{[^}]*\}/g, '')), 'outline removed somewhere: make sure a visible focus style replaces it');

// 5. Images and form controls
for (const m of body.matchAll(/<img\b[^>]*>/gi)) need(/\salt=/.test(m[0]), `img without alt: ${m[0].slice(0, 60)}`);
const labelRanges = [...body.matchAll(/<label\b[^>]*>[\s\S]*?<\/label>/gi)].map(m => [m.index, m.index + m[0].length]);
const labelFor = new Set([...body.matchAll(/<label\b[^>]*\sfor="([^"]+)"/gi)].map(m => m[1]));
for (const m of body.matchAll(/<(input|select|textarea)\b[^>]*>/gi)) {
  const tag = m[0];
  if (/type="(hidden|submit|button|reset)"/i.test(tag)) continue;
  const id = (tag.match(/\sid="([^"]+)"/) || [])[1];
  const ok = (id && labelFor.has(id)) || /aria-label(ledby)?=/.test(tag) || labelRanges.some(([a, b]) => m.index > a && m.index < b);
  need(ok, `form control without a label: ${tag.slice(0, 70)}`);
}
for (const m of body.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/gi)) {
  const inner = m[1].replace(/<svg[\s\S]*?<\/svg>/gi, '').replace(/<[^>]+>/g, '').trim();
  need(inner || /aria-label=/.test(m[0]), 'button with no text and no aria-label');
}

// 6. Token contrast, light and dark (WCAG 2 ratio on the hex tokens in :root)
function tokens(block) {
  const out = {};
  for (const m of block.matchAll(/(--[a-z0-9-]+)\s*:\s*(#[0-9a-f]{6})\b/gi)) out[m[1]] = m[2];
  return out;
}
function lum(hex) {
  const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(v => v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const rootBlock = (css.match(/:root\s*\{([\s\S]*?)\n\}/) || [])[1] || '';
const darkBlock = (css.match(/prefers-color-scheme:\s*dark\)\s*\{\s*:root\s*\{([\s\S]*?)\}\s*\}/) || [])[1] || '';
const light = tokens(rootBlock), dark = { ...light, ...tokens(darkBlock) };
const pairs = [
  ['--ink', '--bg', 4.5], ['--ink-2', '--bg', 4.5], ['--ink-3', '--bg', 4.5], ['--ink-3', '--surface', 4.5],
  ['--ink', '--sunken', 4.5], ['--ink-2', '--sunken', 4.5], ['--accent', '--bg', 4.5], ['--accent', '--surface', 4.5],
  ['--accent-ink', '--accent', 4.5], ['--bg', '--ink', 4.5], ['--ink', '--accent-soft', 4.5],
  ['--err', '--bg', 4.5], ['--err', '--surface', 4.5], ['--ok', '--bg', 4.5], ['--warn', '--bg', 4.5],
  ['--ink', '--err-soft', 4.5], ['--ink', '--ok-soft', 4.5], ['--ink', '--warn-soft', 4.5],
  ['--line-strong', '--surface', 3], ['--focus', '--bg', 3],
];
if (Object.keys(light).length) {
  for (const [name, set] of [['light', light], ['dark', dark]]) {
    for (const [fg, bg, min] of pairs) {
      if (!set[fg] || !set[bg]) continue;
      const r = ratio(set[fg], set[bg]);
      need(r >= min, `${name}: ${fg} on ${bg} is ${r.toFixed(2)}:1, needs ${min}:1`);
    }
  }
} else warnings.push('no hex colour tokens found in :root, contrast not checked');
const leading = Number((rootBlock.match(/--leading-tight\s*:\s*([\d.]+)/) || [])[1]);
if (leading) warn(leading >= 1.15, `--leading-tight is ${leading}: below 1.15 stacked Vietnamese marks collide`);

// 7. Token block still matches base.css
if (basePath) {
  const base = fs.readFileSync(basePath, 'utf8').trim();
  const inlined = (html.match(/\/\* base:start[^*]*\*\/\n([\s\S]*?)\n\/\* base:end \*\//) || [])[1];
  if (!inlined) warnings.push('no base:start / base:end markers, token block not compared');
  else warn(inlined.trim() === base, 'inlined token block differs from base.css (expected once the page is rethemed; update base.css or ignore)');
}

// 8. Tells of an unadapted or generated page
warn(!/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u.test(text), 'emoji or pictograph characters in the text');
warn(count(/ · /g, text) === 0, 'meta strings joined with middle dots');
warn(!/background-clip:\s*text/.test(css), 'gradient text (background-clip: text)');
warn(count(/text-transform:\s*uppercase/g, css) <= 1, 'uppercase used in more than one rule: check for tracked eyebrow labels over every heading');
warn(!/lorem ipsum/i.test(text), 'lorem ipsum in the text');

// 9. Leftover sample content
const leftovers = [
  [count(/\sdata-sample[\s>=]/g), 'elements still marked data-sample'],
  [count(/class="[^"]*\bsample-note\b/g), 'sample-note bar(s)'],
  [count(/class="[^"]*\bslot\b/g), 'empty image slot(s)'],
  [count(/example\.com/g, noComments), 'example.com address(es)'],
  [count(/\b000 000 0000\b|\+1 ?000/g, text), 'placeholder phone number(s)'],
  [/\(sample[^)]*\)/i.test(title || '') ? 1 : 0, '"(sample)" in the <title>'],
  [count(/\b(Author Name|Presenter Name|Studio Name|Example (Street|Town|Editions))\b/g, text), 'placeholder name(s)'],
];
for (const [n, label] of leftovers) if (n) (ship ? errors : todo).push(`${n} ${label}`);

const line = (tag, list) => list.forEach(m => console.log(`${tag}  ${m}`));
console.log(file);
line('ERROR', errors); line('WARN ', warnings); line('TODO ', todo);
console.log(`${errors.length} error(s), ${warnings.length} warning(s), ${todo.length} item(s) of sample content to replace`);
process.exit(errors.length ? 1 : 0);
