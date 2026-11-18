#!/usr/bin/env node
// deck-lint: counts the words on every slide of a deck built on assets/deck.html and
// flags slides that break the budgets in SKILL.md. Read-only, no dependencies.
//
//   node deck-lint.mjs deck.html [--mode present|read] [--lang en|vi]
//        [--title-max N] [--body-max N] [--bullets-max N] [--para-max N]
//        [--title-chars N] [--minutes-per-slide N] [--wpm N] [--json]
//
// Exit 0: no flags. Exit 1: at least one flag. Exit 2: bad usage or no slides found.
// It reads text only. It cannot see overflow, contrast, alignment or whether the story is right.

import fs from 'node:fs';

const LAYOUTS = ['title', 'section', 'statement', 'number', 'figures', 'chart', 'compare', 'process', 'image', 'quote', 'table', 'close'];
// Vietnamese writes each syllable as a separate word, so the same sentence counts about 1.5 times as many.
const BUDGET = {
  en: { title: 10, body: 30, para: 25, readBody: 75, readPara: 40, wpm: 130, labelMin: 4 },
  vi: { title: 15, body: 45, para: 38, readBody: 110, readPara: 60, wpm: 190, labelMin: 6 },
};
const LABEL_START = /^(chart|figure|graph|table|overview|results?|summary|agenda|introduction|background|data|numbers|metrics|timeline|roadmap|next steps|conclusion|biểu đồ|hình|bảng|tổng quan|kết quả|tóm tắt|giới thiệu|số liệu|lộ trình|kế hoạch|kết luận|nội dung|bối cảnh)\b[\s:.-]*/i;

function usage(msg) {
  if (msg) process.stderr.write(`deck-lint: ${msg}\n`);
  process.stderr.write('usage: node deck-lint.mjs deck.html [--mode present|read] [--lang en|vi] [--title-max N] [--body-max N] [--bullets-max N] [--para-max N] [--title-chars N] [--minutes-per-slide N] [--wpm N] [--json]\n');
  process.exit(2);
}

const args = process.argv.slice(2);
const opt = { mode: 'present', json: false };
let file = null;
for (let i = 0; i < args.length; i++) {
  const a = args[i];
  if (a === '--json') opt.json = true;
  else if (a === '-h' || a === '--help') usage();
  else if (a.startsWith('--')) {
    const key = a.slice(2).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
    const val = args[++i];
    if (val === undefined) usage(`${a} needs a value`);
    if (key === 'mode' || key === 'lang') opt[key] = val;
    else if (['titleMax', 'bodyMax', 'bulletsMax', 'paraMax', 'titleChars', 'minutesPerSlide', 'wpm'].includes(key)) {
      const n = Number(val);
      if (!Number.isFinite(n) || n <= 0) usage(`${a} needs a positive number`);
      opt[key] = n;
    } else usage(`unknown option ${a}`);
  } else if (!file) file = a;
  else usage(`unexpected argument ${a}`);
}
if (!file) usage('no file given');
if (!['present', 'read'].includes(opt.mode)) usage('--mode is present or read');

let html;
try { html = fs.readFileSync(file, 'utf8'); } catch (e) { usage(`cannot read ${file}: ${e.message}`); }

const langAttr = (html.match(/<html\b[^>]*\blang\s*=\s*["']?([a-zA-Z-]+)/i) || [])[1] || 'en';
const lang = opt.lang || (langAttr.toLowerCase().startsWith('vi') ? 'vi' : 'en');
if (!BUDGET[lang]) usage('--lang is en or vi');
const base = BUDGET[lang];
const read = opt.mode === 'read';   // a deck sent to be read alone carries the explanation on the slide
const limits = {
  title: opt.titleMax ?? base.title,
  titleChars: opt.titleChars ?? 80,
  body: opt.bodyMax ?? (read ? base.readBody : base.body),
  para: opt.paraMax ?? (read ? base.readPara : base.para),
  bullets: opt.bulletsMax ?? 4,
  tableRows: 5,
  tableCols: 4,
};
const minutesPerSlide = opt.minutesPerSlide ?? 1.5;
const wpm = opt.wpm ?? base.wpm;

const ENT = { nbsp: ' ', amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", ndash: '-', mdash: '-', hellip: '...', middot: '·' };
function text(fragment) {
  return fragment
    .replace(/<(script|style)\b[\s\S]*?<\/\1>/gi, ' ')
    .replace(/<\/?(em|strong|b|i|u|a|small|sub|sup|code|mark)\b[^>]*>/gi, '')   // inline tags do not split a word
    .replace(/<[^>]+>/g, ' ')
    .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(Number(d)))
    .replace(/&([a-z]+);/gi, (m, n) => ENT[n.toLowerCase()] ?? ' ')
    .replace(/\s+/g, ' ').trim();
}
const words = (s) => (s.match(/[^\s]*[\p{L}\p{N}][^\s]*/gu) || []).length;
const attr = (tag, name) => { const m = tag.match(new RegExp(`\\b${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`, 'i')); return m ? (m[1] ?? m[2]) : null; };
function cut(src, re) { const found = []; const rest = src.replace(re, (m) => { found.push(m); return ' '; }); return [rest, found]; }

const clean = html.replace(/<!--[\s\S]*?-->/g, ' ');
const sectionRe = /<section\b([^>]*)>([\s\S]*?)<\/section>/gi;
const slides = [];
let m;
while ((m = sectionRe.exec(clean))) {
  const open = `<section${m[1]}>`;
  const cls = (attr(open, 'class') || '').split(/\s+/).filter(Boolean);
  if (!cls.includes('slide')) continue;
  let inner = m[2];
  const flags = [];

  const layoutNames = cls.filter((c) => c.startsWith('slide--')).map((c) => c.slice(7));
  const layout = layoutNames.find((n) => LAYOUTS.includes(n)) || layoutNames[0] || '';
  if (!layoutNames.length) flags.push('layout: no slide--NAME class');
  else if (!LAYOUTS.includes(layout)) flags.push(`layout: "${layout}" is not one of the twelve`);

  let notes, svgs, tables, kickers;
  [inner, notes] = cut(inner, /<aside\b[^>]*class\s*=\s*["'][^"']*\bnotes\b[^"']*["'][^>]*>[\s\S]*?<\/aside>/gi);
  [inner, svgs] = cut(inner, /<svg\b[\s\S]*?<\/svg>/gi);
  [inner, tables] = cut(inner, /<table\b[\s\S]*?<\/table>/gi);
  [inner, kickers] = cut(inner, /<p\b[^>]*class\s*=\s*["'][^"']*\bkicker\b[^"']*["'][^>]*>[\s\S]*?<\/p>/gi);
  const hasPicture = svgs.length > 0 || /<(img|picture|canvas|video)\b/i.test(inner);

  // Title: the first h1 or h2, else data-title on the section.
  let title = '';
  const h = inner.match(/<(h1|h2)\b[^>]*>([\s\S]*?)<\/\1>/i);
  if (h) { title = text(h[2]); inner = inner.replace(h[0], ' '); }
  else title = (attr(open, 'data-title') || '').trim();
  const titleWords = words(title);
  const longTitle = layout === 'statement';   // on a statement slide the sentence is the whole slide
  const titleMax = longTitle ? limits.title * 2 : limits.title;
  if (!title) flags.push('no-title: add an h2, or data-title on a quote slide');
  else {
    if (titleWords > titleMax) flags.push(`title-long: ${titleWords} words (max ${titleMax})`);
    else if (!longTitle && title.length > limits.titleChars) flags.push(`title-long: ${title.length} characters (max ${limits.titleChars}, about two lines)`);
  }

  // Bullets and paragraphs.
  const liCount = (inner.match(/<li\b/gi) || []).length;
  if (liCount > limits.bullets) flags.push(`bullets: ${liCount} list items (max ${limits.bullets})`);
  if (/<li\b(?:(?!<\/li>)[\s\S])*<(ul|ol)\b/i.test(inner)) flags.push('nested-bullets: a list inside a list item');
  let longest = 0;
  for (const p of inner.matchAll(/<(p|li)\b[^>]*>((?:(?!<\/?\1\b)[\s\S])*)<\/\1>/gi)) longest = Math.max(longest, words(text(p[2])));
  if (longest > limits.para) flags.push(`paragraph: a block of ${longest} words (max ${limits.para})`);

  const bodyWords = words(text(inner));
  if (bodyWords > limits.body) flags.push(`body-long: ${bodyWords} words (max ${limits.body})`);

  // Tables are counted apart from the body and held to a size.
  let tableWords = 0;
  for (const t of tables) {
    tableWords += words(text(t));
    const rows = t.match(/<tr\b[\s\S]*?<\/tr>/gi) || [];
    const bodyRows = (t.match(/<tbody\b[\s\S]*?<\/tbody>/i) || [t])[0].match(/<tr\b/gi) || [];
    const cols = Math.max(0, ...rows.map((r) => (r.match(/<t[hd]\b/gi) || []).length));
    const nRows = /<thead\b/i.test(t) ? bodyRows.length : Math.max(0, rows.length - 1);
    if (nRows > limits.tableRows || cols > limits.tableCols) flags.push(`table-size: ${nRows} rows by ${cols} columns (max ${limits.tableRows} by ${limits.tableCols})`);
  }

  // Best effort: a slide that shows a chart, picture or table needs a title that says what it shows.
  if (title && (hasPicture || tables.length || layout === 'chart' || layout === 'image')) {
    if (LABEL_START.test(title) && titleWords <= base.labelMin + 2) flags.push('label-title: the title names the exhibit; state what it shows');
    else if (titleWords < base.labelMin) flags.push(`label-title: ${titleWords} words is a label; state what the exhibit shows`);
  }

  slides.push({
    n: slides.length + 1, layout, title, titleWords, bodyWords, tableWords, bullets: liCount,
    notesWords: words(text(notes.join(' '))), steps: (m[2].match(/\bdata-step\s*=/gi) || []).length, flags,
  });
}

if (!slides.length) usage('no <section class="slide ..."> found; is this deck built on assets/deck.html?');

for (let i = 1; i < slides.length; i++) {
  const a = slides[i - 1].title.toLowerCase(), b = slides[i].title.toLowerCase();
  if (a && a === b) slides[i].flags.push(`repeat-title: same title as slide ${i}`);
}

const structural = new Set(['title', 'section']);
const content = slides.filter((s) => !structural.has(s.layout)).length;
const notesWords = slides.reduce((t, s) => t + s.notesWords, 0);
const withNotes = slides.filter((s) => s.notesWords > 0).length;
const totals = {
  file, lang, mode: opt.mode, limits,
  slides: slides.length, contentSlides: content,
  wordsOnSlides: slides.reduce((t, s) => t + s.titleWords + s.bodyWords + s.tableWords, 0),
  notesWords, slidesWithoutNotes: slides.length - withNotes,
  minutesBySlides: Math.round((content * minutesPerSlide + (slides.length - content) * 0.3) * 10) / 10,
  minutesByNotes: withNotes >= slides.length / 2 ? Math.round((notesWords / wpm) * 10) / 10 : null,
  flagged: slides.filter((s) => s.flags.length).length,
  flags: slides.reduce((t, s) => t + s.flags.length, 0),
};

if (opt.json) {
  process.stdout.write(JSON.stringify({ totals, slides }, null, 2) + '\n');
} else {
  const pad = (s, n) => String(s).padEnd(n);
  const out = [];
  out.push(`${file}: ${slides.length} slides, lang ${lang}, mode ${opt.mode}; budgets: title ${limits.title} words, body ${limits.body}, block ${limits.para}, bullets ${limits.bullets}`);
  out.push(' #  layout     title body list  title            (words in title, words in body without notes, chart labels and tables, list items)');
  for (const s of slides) {
    out.push(`${String(s.n).padStart(2)}  ${pad(s.layout || '?', 10)} ${String(s.titleWords).padStart(5)} ${String(s.bodyWords).padStart(4)} ${String(s.bullets).padStart(4)}  ${s.title || '(none)'}`);
    for (const f of s.flags) out.push(`      FLAG ${f}`);
  }
  out.push('', 'Ghost deck (titles only; they should carry the argument on their own):');
  for (const s of slides) out.push(`${String(s.n).padStart(2)}. ${s.title || '(no title)'}`);
  out.push('');
  out.push(`Totals: ${totals.wordsOnSlides} words on ${slides.length} slides (${content} content), ${notesWords} words of notes, ${totals.slidesWithoutNotes} slides without notes.`);
  out.push(`Talk time: about ${totals.minutesBySlides} min at ${minutesPerSlide} min per content slide` + (totals.minutesByNotes !== null ? `; the notes alone, read aloud at ${wpm} words a minute, take about ${totals.minutesByNotes} min (notes are cues, so expect less than the talk).` : '.'));
  out.push(totals.flags ? `FLAGS: ${totals.flags} on ${totals.flagged} slides.` : 'OK: no flags.');
  process.stdout.write(out.join('\n') + '\n');
}
process.exit(totals.flags ? 1 : 0);
