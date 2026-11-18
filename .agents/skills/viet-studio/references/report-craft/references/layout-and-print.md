# Layout and print: the template, adapting it, PDF export, Word mapping

Read this at step 5: before changing the template's layout, fonts or colours, before exporting to PDF, or when the user asks for a Word document.

## Contents

1. The template's parts
2. Adapting it to a real report
3. Tokens to change for a brand or theme
4. The screen layout
5. The print CSS explained
6. Exporting to PDF with headless Chromium
7. Looking at the pages
8. Mapping the structure to a Word document
9. Common print faults and their fixes

## 1. The template's parts

`assets/report.html` is one file: the kit's base token block, a report block of CSS, the content, and 15 lines of script that mark the current section in the side list (the page reads the same without it).

| Part | Markup | Notes |
| --- | --- | --- |
| Sample bar | `p.sample-note` | Screen only. Delete it when no sample content is left. |
| Cover | `header.cover` with `.cover__label`, `h1`, `.cover__sub`, `dl.meta` | Label line, title that states the finding, one-line subtitle, four meta fields |
| Section list | `nav.rail` | Screen only, shown from 60rem wide, sticky. Short names, not the full headings. |
| Summary | `section.summary#tom-tat` | Larger text, a strong rule above. At most two paragraphs. |
| Key figures | `dl.keyfigs` | Three `div`s; `.is-key` colours one value in the accent. |
| Section | `section#s1` with `h2 > span.sec-num` | The number is real text, so it survives copy, conversion and the outline check. |
| Subsection | `h3` | Third level is bold run-in text (`<strong>` at the start of a paragraph or list item). |
| Figure or table | `figure > figcaption (.label + .fig-title)`, the content, `p.fig-note` | Tables sit in `div.table-scroll > table.data`. |
| Chart | `svg.chart` inside a figure | Inline SVG, coloured by classes. |
| Callout | `div.callout` (decision) or `div.callout.callout--risk` | A mono label, then one paragraph. |
| Options | `table.data.options` | `col.crit` for the criteria column, `.is-pick` on the recommended column. |
| Next steps | `table.data.steps` | Number, action, owner, date. |
| Appendix | `section.appendix#phu-luc` | Starts a new page in print. Lettered: A, A.1. |
| Sources and notes | `section#nguon > ol.notes` | Last, after the appendix, so both can cite into it. |

## 2. Adapting it to a real report

1. Copy the file. Change `<html lang>` if the report is in English.
2. Edit the three strings that repeat the short title together: `<title>`, `.cover__label` and the `content` of `@top-left` in the `@page` rule.
3. Replace every element carrying `data-sample`, then remove the attribute. Search for "Dữ liệu mẫu": it appears in the cover label and in `@top-right` of the `@page` rule. Delete both and the `.sample-note` bar only when no sample content remains.
4. Add or remove sections as the skeleton from `report-types.md` requires. Keep `id`s unique and update `nav.rail` to match.
5. Remove parts the report does not need (key figures, options table, appendix). An empty part kept for symmetry is noise.
6. Recompute every chart from the real data (`evidence.md`, section 4).
7. For a report over about 8 pages, add a contents list after the summary: an ordered list of links to the `h2` headings. In print, Chromium cannot fill in page numbers for it, so list section numbers and headings only.
8. For a one-page status report, drop the rail, the key figures and the appendix, and reduce the cover to label, title and meta.

Do not add: a logo wall, a full-page cover, background images, coloured section bands, icons beside headings, more than one accent colour. Each makes the report look busier and no clearer.

## 3. Tokens to change for a brand or theme

The file starts with the kit's base block (the same token names as `page-templates`), then a second `:root` block with the report's own choices. Change values there; nothing below holds a literal colour or font name, with two exceptions listed at the end of this section.

| Token | Controls | Template value |
| --- | --- | --- |
| `--font-display`, `--font-body` | Heading and text face | Newsreader, falling back to Noto Serif and Times New Roman |
| `--font-mono` | Labels, meta, running header | Geist Mono, falling back to system mono |
| `--weight-head`, `--tracking-head`, `--leading-tight` | Heading setting | 500, -0.012em, 1.2 |
| `--accent`, `--accent-soft` | Key figure, highlighted row, recommended option, callout rule, chart key series | From the base block |
| `--warn` | Risk callout, sample label | From the base block |
| `--measure` | Width of the reading column on screen | 34.5rem, about 70 characters |
| `--report-text`, `--report-small`, `--report-label` | Body, table and caption, mono label sizes | 1.125rem, 0.9375rem, 0.75rem |
| `--report-h1`, `--report-h2`, `--report-h3`, `--report-figure` | Title, section, subsection, key-figure sizes | See the file |
| `--margin-col` (print block only) | Width of the left margin column on paper | 40mm |

Changing the typeface:

- Pick a pairing from the `ui-craft` type library if that skill is installed, or any face whose Google Fonts page lists the Vietnamese subset. A face without it renders ế, ữ, ộ in a fallback font mid-word.
- Replace the font `<link>` and the three font tokens. Keep a system fallback in each stack, so the page still works when the font request fails.
- A sans-serif body (Be Vietnam Pro, Inter Tight) is wider per character than Newsreader: lower `--measure` to about 33rem and the print body size to 10pt, then re-measure the line length (count the characters in a few full lines; aim for 60 to 75).
- Keep `--leading-tight` at 1.2 or more: Vietnamese capitals with stacked marks (Ế, Ộ) collide with the line above when headings are set tighter.

Changing the colours: replace `--accent` and `--accent-soft` in the base block (light and dark) and in the `@media print` block, which restates the light values so that print never depends on the screen theme. Check the accent against white at 4.5:1 or better, because it is used for text.

The two places with literal values: the `@page` margin boxes (custom properties do not reach them, so face, size and colour are written out) and the `@media print` token block.

## 4. The screen layout

- A centred container (`--container: 62rem`) holds the cover across its full width, then a two-column grid: the 12rem section list and the reading column at `--measure`.
- Below 60rem the list is hidden and the column sits alone. Below 40rem the meta becomes two columns, the key figures stack, and tables keep a minimum width and scroll sideways inside `.table-scroll` instead of squeezing until words break.
- The dark theme comes from the base block through `prefers-color-scheme`. Charts follow it because they are coloured by tokens.
- The page must not scroll sideways at 390px. Check after adding any wide table or long unbroken string.

## 5. The print CSS explained

```css
@page {
  size: A4;
  margin: 20mm 22mm 22mm 22mm;
  @top-left { content: "Tổng kết quý III/2026, Hạt Dẻ"; ... }   /* running title */
  @top-right { content: "Dữ liệu mẫu"; ... }
  @bottom-right { content: counter(page) " / " counter(pages); ... }
}
@page :first { margin-top: 24mm; @top-left { content: none; } @top-right { content: none; } }
```

- **Page size and margins** come from `@page`, so the PDF is the same whoever prints it.
- **Running title and page number** use page-margin boxes. Chromium supports them from version 131; older versions ignore them silently and the pages have no header or footer. Section 6 gives the fallback. Firefox and Safari do not support them at the time of writing; export with Chromium.
- **First page** has no running header, since the cover already carries the title.

Inside `@media print`:

- **Light tokens restated**, `color-scheme: light`, white background. A reader in dark mode still gets a light PDF.
- **`print-color-adjust: exact`** keeps the tint of the highlighted row and the chart fills. Without it, and without background printing enabled, the highlight disappears; the template still marks key rows in bold so the meaning survives.
- **Sizes in points**: body 10.5pt, small 9pt, labels 7pt, title 25pt, section headings 15pt.
- **The margin column**: `.layout` gets `padding-left: var(--margin-col)`, and section numbers, the summary label and figure labels are absolutely positioned into that space. The text column is then about 126mm wide, which gives roughly 70 to 75 characters per line at 10.5pt. Tables and figures use the same column.
- **Breaks**:
  - `h1, h2, h3, figcaption { break-after: avoid; }` keeps a heading with what follows.
  - `figure, tr, .callout, .keyfigs, .summary { break-inside: avoid; }` keeps evidence whole. A table longer than a page still breaks between rows, and `thead { display: table-header-group; }` repeats its header.
  - `.appendix { break-before: page; }` starts the appendix on a new page. Add `class="page-break"` to any major section that should also start one; do this in reports over about 8 pages, where sections are long enough to fill pages. In a short report, forced breaks leave half-empty pages.
  - `orphans: 3; widows: 3;` on paragraphs.
- **Links**: `a[href^="http"]::after { content: " (" attr(href) ")"; }` prints the address after an external link. Internal links print as plain text.
- **Hidden in print**: the sample bar, the skip link, the section list, the closing line.

## 6. Exporting to PDF with headless Chromium

With Playwright (or `playwright-core` and an installed Chromium):

```js
import { chromium } from 'playwright';

const browser = await chromium.launch();
const page = await browser.newPage();
await page.goto('file:///absolute/path/report.html', { waitUntil: 'networkidle' });
await page.evaluate(() => document.fonts.ready);       // or the PDF is set in the fallback face

const old = parseInt(browser.version(), 10) < 131;      // no @page margin boxes before 131
await page.pdf({
  path: 'report.pdf',
  format: 'A4',
  printBackground: true,          // row highlights and chart fills
  preferCSSPageSize: true,        // take margins from @page
  ...(old ? {
    displayHeaderFooter: true,
    headerTemplate: '<span></span>',
    footerTemplate: '<div style="width:100%;padding:0 22mm;font:8pt monospace;color:#626c72;display:flex;justify-content:space-between"><span class="title"></span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>',
  } : {}),
});
await browser.close();
```

- The fallback footer prints the document `<title>` on the left and "page / total" on the right, on every page including the first. Use one mechanism, never both: on Chromium 131 or later, leaving `displayHeaderFooter` on prints two footers.
- The header and footer templates cannot use the page's fonts or CSS; style them inline.
- Without a script: open the file in Chrome or Edge, print, choose "Save as PDF", paper A4, margins "Default", and tick "Background graphics". Untick the browser's own "Headers and footers", which would add the file path and date.
- With no network at export time, the fonts fall back to the system stack. The layout holds; check that line breaks and page breaks are still acceptable.

## 7. Looking at the pages

Rendering is not checking. Convert the PDF to one image per page and look at every page:

```bash
pdftoppm -png -r 80 report.pdf page                 # poppler: page-1.png, page-2.png ...
gs -q -dNOPAUSE -dBATCH -sDEVICE=png16m -r80 -dTextAlphaBits=4 -dGraphicsAlphaBits=4 -sOutputFile=page-%d.png report.pdf   # Ghostscript
```

Also take screenshots of the HTML at 1440px and 390px wide, in light and dark. On each image check:

- Page 1 holds the title, the summary and the ask.
- No heading is the last thing on a page; no table row, figure or callout is split.
- No page is under about a quarter full, except the last.
- No chart label is clipped or overlapping; chart text is at least 7pt on paper.
- Vietnamese diacritics are intact, in headings especially, and in the same face as the letters around them.
- The running title and page numbers are present from page 2.
- On a phone: no sideways scroll, tables scroll inside their box.

Fix, re-export and look again. Two rounds is normal.

## 8. Mapping the structure to a Word document

When the user asks for a .docx, the structure, headings and evidence rules of this skill still apply, and the page design maps as below. Producing the .docx file itself needs a docx tool or skill (a document library, or Word) and is outside this skill; hand that tool this mapping.

| Report part | In Word |
| --- | --- |
| Page | A4, margins about 25mm left and right, 22mm top and bottom. The margin-column layout does not transfer well; use a single text column and 11pt body to hold the measure near 80 characters, or a wider left margin of 45mm for a closer match. |
| Title | The built-in Title style, 24 to 26pt, weight regular or medium, left-aligned. No cover page; the summary follows on page 1. |
| Label line, meta | A small paragraph above the title; meta as a four-column borderless table or one line separated by commas. |
| Section headings | Built-in Heading 1, Heading 2, Heading 3 (never bold body text), so that the navigation pane and an automatic table of contents work. Set "Keep with next" on each. Type the numbers or use a linked multilevel list; do not mix the two. |
| Summary | Body paragraphs at 12pt with a top border on the first; or a single-cell table with only top and bottom borders. |
| Key figures | A three-column borderless table: label, value at 22 to 24pt, comparison line. |
| Tables | One table style for the whole document: no vertical borders, a 0.75pt rule under the header row, 0.5pt between rows, numbers right-aligned, header row set to repeat on each page, rows not allowed to break across pages. |
| Captions | Word's caption feature (Insert Caption) above each table and figure, so numbering updates itself; the finding is the caption text. The unit and source note is a small paragraph below. |
| Charts | Insert as an image exported from the HTML version (SVG or a PNG at 2x), or build a native Word chart following the same rules. |
| Callout | A paragraph with a left border in the accent colour and an indent; no text box, which floats and breaks pagination. |
| Header and footer | Short title left, "Page X of Y" field right, 8pt; "Different first page" ticked. |
| Notes | Word footnotes or endnotes, so numbering is automatic. |
| Fonts | A face installed on the reader's machine that covers Vietnamese (Times New Roman, Arial, Calibri, Cambria all do), or embed the fonts in the file. A web font named in the document and missing on the reader's machine is silently replaced. |
| Appendix | Starts with a page break before its heading. |

After the file is produced, convert it to PDF and look at the pages exactly as in section 7.

## 9. Common print faults and their fixes

| Fault | Cause | Fix |
| --- | --- | --- |
| No header or page number in the PDF | Chromium older than 131 | Use the footer fallback in section 6 |
| Two footers | `displayHeaderFooter` on with a Chromium that supports margin boxes | Turn one off |
| Row highlight or chart colour missing | Background printing off | `printBackground: true`, or tick "Background graphics" |
| Dark page in the PDF | Print token block removed or overridden | Keep the light tokens inside `@media print` |
| Heading stranded at a page bottom | A long unbreakable figure follows it | Move a paragraph above the figure, shorten the figure, or add `class="page-break"` to the section |
| Large white gap at a page bottom | A figure with `break-inside: avoid` did not fit | Reorder text and figure, or reduce the figure's height; for a long table, allow it to break by removing it from the `figure` rule |
| Nearly empty last page | A forced break or a few stray lines | Cut text, tighten one figure, or remove the forced break |
| Diacritics in a different face | The font lacks Vietnamese or was not loaded when the PDF was made | Choose a face with the Vietnamese subset; wait for `document.fonts.ready` |
| Table text breaking mid-word on a phone | Table narrower than its content | Keep it inside `.table-scroll`; it has a minimum width below 40rem |
| URL printed twice | The link text is itself the URL | Use words as link text |
