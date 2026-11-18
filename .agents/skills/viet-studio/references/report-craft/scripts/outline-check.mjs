#!/usr/bin/env node
// Outline check for a report draft. Node standard library only, read-only.
//
//   node outline-check.mjs report.html
//   node outline-check.mjs report.md --json
//
// Prints the heading outline, then flags:
//   - a heading level that skips (h2 straight to h4)
//   - more than three levels below the title
//   - a heading of one or two words that is not a conventional label
//   - no summary before the second section
//   - a figure or table without a caption
//   - a paragraph over 120 words
// Exit 0: nothing flagged. Exit 1: something flagged. Exit 2: bad usage.
//
// It reads the text with regular expressions and does not render anything. It
// cannot tell whether a heading states a real finding, whether a number is
// right, or how the pages look. A clean run is not a review.

import { readFileSync } from 'node:fs';
import { extname } from 'node:path';

const args = process.argv.slice(2);
const json = args.includes('--json');
const file = args.find((a) => !a.startsWith('--'));
if (!file) {
  console.error('usage: node outline-check.mjs <report.html|report.md> [--json]');
  process.exit(2);
}
let raw;
try { raw = readFileSync(file, 'utf8'); } catch (e) {
  console.error(`cannot read ${file}: ${e.message}`);
  process.exit(2);
}

const LONG_PARAGRAPH = 120; // words
// Section names a reader looks for by name. Compared without accents or case.
const LABELS = [
  'tom tat', 'tong quan', 'muc luc', 'noi dung', 'phu luc', 'nguon', 'ghi chu', 'nguon va ghi chu',
  'ket luan', 'de xuat', 'kien nghi', 'viec can lam', 'buoc tiep theo', 'tai lieu tham khao',
  'summary', 'executive summary', 'contents', 'appendix', 'sources', 'notes', 'references',
  'next steps', 'conclusion', 'recommendation', 'recommendations', 'method', 'methodology',
];
const SUMMARY = /(tom tat|tong quan|summary|tl;dr|abstract)/;

const plain = (s) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase();
const words = (s) => s.trim().split(/\s+/).filter(Boolean);
const decode = (s) => s.replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'");
const strip = (s) => decode(s.replace(/<[^>]+>/g, ' ')).replace(/\s+/g, ' ').trim();
// A leading section number ("1", "2.1", "A", "A.2") is not part of the wording.
const unnumber = (s) => s.replace(/^\s*(?:(?:\d+|[A-Z])(?:\.\d+)*[.)]?\s+)(?=\S)/, '');
const lineOf = (text, index) => text.slice(0, index).split('\n').length;

const headings = [];   // { level, text, line }
const flags = [];      // { line, kind, message }
const flag = (line, kind, message) => flags.push({ line, kind, message });
let summaryAt = -1;    // line of the first summary marker
let paragraphs = [];   // { line, text }

const isHtml = /\.html?$/i.test(extname(file)) || /<html[\s>]|<body[\s>]|<h[1-6][\s>]/i.test(raw);

if (isHtml) {
  // Blank out comments, style and script, keeping the line count.
  const blank = (m) => m.replace(/[^\n]/g, ' ');
  const text = raw.replace(/<!--[\s\S]*?-->/g, blank).replace(/<style[\s\S]*?<\/style>/gi, blank).replace(/<script[\s\S]*?<\/script>/gi, blank);

  for (const m of text.matchAll(/<h([1-6])\b[^>]*>([\s\S]*?)<\/h\1>/gi)) {
    headings.push({ level: Number(m[1]), text: strip(m[2]), line: lineOf(text, m.index) });
  }
  const marker = text.search(/<[a-z0-9]+\b[^>]*\b(?:class|id)="[^"]*(?:summary|tom-tat|abstract)[^"]*"/i);
  if (marker > -1) summaryAt = lineOf(text, marker);

  // Figures need a figcaption; tables need a caption or a captioned figure around them.
  const figures = [...text.matchAll(/<figure\b[^>]*>[\s\S]*?<\/figure>/gi)].map((m) => ({ start: m.index, end: m.index + m[0].length, html: m[0] }));
  for (const f of figures) {
    if (!/<figcaption\b/i.test(f.html)) flag(lineOf(text, f.start), 'no-caption', 'figure without a figcaption');
    else if (!strip((f.html.match(/<figcaption\b[^>]*>([\s\S]*?)<\/figcaption>/i) || [])[1] || '')) flag(lineOf(text, f.start), 'no-caption', 'figure with an empty figcaption');
  }
  for (const m of text.matchAll(/<table\b[^>]*>[\s\S]*?<\/table>/gi)) {
    const inFigure = figures.some((f) => m.index > f.start && m.index < f.end);
    if (!inFigure && !/<caption\b/i.test(m[0])) flag(lineOf(text, m.index), 'no-caption', 'table without a caption (use <caption>, or a <figure> with a <figcaption>)');
  }
  for (const m of text.matchAll(/<(svg|img)\b[^>]*>/gi)) {
    const inFigure = figures.some((f) => m.index > f.start && m.index < f.end);
    const decorative = /aria-hidden="true"|role="presentation"|alt=""/i.test(m[0]);
    if (!inFigure && !decorative && m[1].toLowerCase() === 'img') flag(lineOf(text, m.index), 'no-caption', 'image outside a figure: give it a figure and a caption, or mark it decorative with alt=""');
  }
  paragraphs = [...text.matchAll(/<p\b[^>]*>([\s\S]*?)<\/p>/gi)].map((m) => ({ line: lineOf(text, m.index), text: strip(m[1]) }));
} else {
  const lines = raw.split('\n');
  let fence = false;
  let buf = [];
  let bufLine = 0;
  const flush = () => { if (buf.length) paragraphs.push({ line: bufLine, text: buf.join(' ') }); buf = []; };
  const isCaption = (s) => /^\s*(?:\*\*|__|\*|_)?\s*(?:bảng|hình|biểu đồ|table|figure|chart)\s+[\dA-Z][\w.]*\s*[.:]/i.test(s || '');
  const near = (i, step) => { let j = i + step; while (j >= 0 && j < lines.length && !lines[j].trim()) j += step; return lines[j]; };
  lines.forEach((l, i) => {
    if (/^\s*(```|~~~)/.test(l)) { fence = !fence; flush(); return; }
    if (fence) return;
    const h = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(l);
    if (h) { flush(); headings.push({ level: h[1].length, text: h[2].replace(/[*_`]/g, ''), line: i + 1 }); return; }
    const isRow = /^\s*\|.*\|\s*$/.test(l);
    if (isRow) {
      flush();
      const first = i === 0 || !/^\s*\|.*\|\s*$/.test(lines[i - 1]);
      if (first) {
        let end = i; while (end + 1 < lines.length && /^\s*\|.*\|\s*$/.test(lines[end + 1])) end++;
        if (!isCaption(near(i, -1)) && !isCaption(near(end, 1))) flag(i + 1, 'no-caption', 'table without a caption line (start a line next to it with "Bảng 1." or "Table 1:")');
      }
      return;
    }
    const img = /^\s*!\[([^\]]*)\]\([^)]*\)\s*$/.exec(l);
    if (img) {
      flush();
      if (!isCaption(near(i, -1)) && !isCaption(near(i, 1))) flag(i + 1, 'no-caption', 'image without a caption line (start a line next to it with "Hình 1." or "Figure 1:")');
      return;
    }
    if (!l.trim() || /^\s*([-*+]|\d+[.)])\s/.test(l) || /^\s*>/.test(l) || /^\s*(---+|\*\*\*+)\s*$/.test(l)) { flush(); return; }
    if (!buf.length) bufLine = i + 1;
    buf.push(l.trim());
  });
  flush();
  const bold = lines.findIndex((l) => SUMMARY.test(plain(l)) && /^\s*(\*\*|__|>)/.test(l));
  if (bold > -1) summaryAt = bold + 1;
}

// Heading checks
const top = headings.length ? Math.min(...headings.map((h) => h.level)) : 1;
const titleLevel = headings.filter((h) => h.level === top).length === 1 ? top : top - 1; // one h1 is the title
const sectionLevel = titleLevel + 1;
headings.forEach((h, i) => {
  const prev = headings[i - 1];
  if (prev && h.level > prev.level + 1) flag(h.line, 'skipped-level', `heading jumps from level ${prev.level} to level ${h.level}: "${h.text}"`);
  if (h.level > titleLevel + 3) flag(h.line, 'too-deep', `more than three levels below the title: "${h.text}"`);
  if (h.level === titleLevel) return;
  const wording = unnumber(h.text);
  const p = plain(wording).replace(/[.:]+$/, '');
  const isLabel = LABELS.some((l) => p === l || p.startsWith(l + ':') || p.startsWith(l + ' '));
  if (!isLabel && words(wording).length <= 2) flag(h.line, 'bare-heading', `heading is a bare label, state the point: "${h.text}"`);
});
if (!headings.length) flag(1, 'no-headings', 'no headings found');
const title = headings.find((h) => h.level === titleLevel);
if (title && words(title.text).length <= 3) flag(title.line, 'bare-title', `title is a label, state the finding: "${title.text}"`);

// Summary before the second section
const sections = headings.filter((h) => h.level === sectionLevel);
const summaryHeading = headings.find((h) => SUMMARY.test(plain(h.text)));
if (summaryHeading && (summaryAt < 0 || summaryHeading.line < summaryAt)) summaryAt = summaryHeading.line;
const realSections = sections.filter((h) => h !== summaryHeading);
const limit = realSections[1] ? realSections[1].line : Infinity;
if (summaryAt < 0) flag(1, 'no-summary', 'no summary found (a heading or a class/id named summary, "Tóm tắt" or similar)');
else if (summaryAt > limit) flag(summaryAt, 'late-summary', 'the summary comes after the second section; it belongs directly under the title');

// Long paragraphs
for (const p of paragraphs) {
  const n = words(p.text).length;
  if (n > LONG_PARAGRAPH) flag(p.line, 'long-paragraph', `paragraph of ${n} words (over ${LONG_PARAGRAPH}): "${p.text.slice(0, 60)}..."`);
}

flags.sort((a, b) => a.line - b.line);
if (json) {
  console.log(JSON.stringify({ file, headings, flags }, null, 2));
} else {
  console.log(`Outline of ${file}`);
  for (const h of headings) console.log(`${String(h.line).padStart(5)}  ${'  '.repeat(Math.max(0, h.level - top))}${h.text}`);
  console.log('');
  if (!flags.length) console.log(`OK: ${headings.length} headings, ${paragraphs.length} paragraphs, nothing flagged. Now read the outline: does it tell the story on its own?`);
  else {
    console.log(`${flags.length} flagged:`);
    for (const f of flags) console.log(`  line ${f.line}: [${f.kind}] ${f.message}`);
  }
}
process.exit(flags.length ? 1 : 0);
