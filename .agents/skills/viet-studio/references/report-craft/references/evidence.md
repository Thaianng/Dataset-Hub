# Evidence: tables, charts, key figures, captions, sources, uncertainty

Read this at step 4 when the report has any data. The snippets use the class names and tokens of `assets/report.html` and can be pasted into it unchanged.

## Contents

1. Which form for which data
2. Captions: finding, unit, source, date
3. Tables
4. Charts
5. Key figures
6. Other figures: screenshots, diagrams, photos
7. Sources and notes
8. Uncertainty: measured, estimated, assumed
9. Numbers in Vietnamese
10. Checks before the report leaves

## 1. Which form for which data

| The reader needs to | Use | Why |
| --- | --- | --- |
| Know one or two numbers | A sentence | A table for two numbers is furniture |
| Remember the three headline results | A key-figure row | Large type says "these are the ones" |
| Look up or compare exact values, several columns | A table | The eye can run along a row and down a column |
| See a trend over time | A line chart | Slope is read faster than a column of numbers |
| See which is biggest, or a gap between items | A bar chart, sorted | Length from a common baseline is the most accurate visual comparison |
| See parts of a whole (2 to 4 parts) | A sentence or a table with a share column | Pie slices are hard to compare; never use more than 4 |
| Compare options on the same criteria | A comparison table, one column per option | Same rows force a fair comparison |
| Check your working | A table in the appendix | Raw data in the body buries the finding |

If the same data is shown as both a table and a chart, one goes to the appendix. The body shows each fact once.

## 2. Captions: finding, unit, source, date

Every table and figure has three parts around it, in this order:

1. A label and a title above. The label is "Bảng 1" or "Hình 1", numbered separately and in order of appearance. The title states the finding as a sentence.
2. The table or chart.
3. A note below: unit, source, date of the data, and anything needed to read it (what is excluded, how an average was weighted).

| Weak title | Title that states the finding |
| --- | --- |
| Doanh thu theo kênh | Ứng dụng tăng 26% và mang lại hơn nửa phần doanh thu tăng thêm |
| Phí giao hàng theo tháng | Phí giao hàng mỗi đơn nhảy từ 21.600 lên 27.300 đồng trong tháng 8 |
| So sánh phương án | Gom tuyến hoàn vốn trong chưa đầy hai quý, hãng thứ hai cần gần bốn quý |

```html
<figure>
  <figcaption>
    <span class="label">Bảng 1</span>
    <span class="fig-title">Ứng dụng tăng 26% và mang lại hơn nửa phần doanh thu tăng thêm</span>
  </figcaption>
  <div class="table-scroll"><table class="data">...</table></div>
  <p class="fig-note">Đơn vị: tỷ đồng. Nguồn: hệ thống quản lý đơn hàng, xuất ngày 05/10/2026.</p>
</figure>
```

Refer to each one from the text by its label ("Bảng 1 cho thấy...") only when the reader has to be sent to it; usually the sentence before it states the finding and the figure follows directly. Never write "bảng dưới đây", because in print the table may land on the next page.

## 3. Tables

- Text columns left-aligned, number columns right-aligned (`class="n"`), headers aligned like their column. Right alignment lines up the digits so magnitudes compare at a glance.
- Same number of decimals down a column. 7,2 and 16,1 compare; 7,2 and 16,13 do not.
- Tabular figures (`font-variant-numeric: tabular-nums`, already set on `.data`), so digits share a width.
- Unit once, in the column header or the note, never repeated in every cell.
- No vertical lines and no zebra stripes. One strong rule under the header, hairlines between rows, a strong rule above the total.
- Highlight at most one row, the one the title talks about (`class="is-key"`). Two highlighted rows highlight nothing.
- Sort rows by what matters (largest first, or time order), not alphabetically, unless the reader looks rows up by name.
- Total or summary row last, marked `class="is-total"`.
- Keep to about 6 columns on A4 portrait. A wider table is split in two, has columns dropped, or goes to the appendix.
- A cell with no value is left empty or holds "chưa có"; never 0, which is a claim.
- Use `<th scope="col">` and `<th scope="row">`, so the table is readable by assistive technology and survives conversion to Word.

```html
<table class="data">
  <thead>
    <tr><th scope="col">Kênh bán</th><th scope="col" class="n">Quý II</th><th scope="col" class="n">Quý III</th><th scope="col" class="n">Thay đổi</th></tr>
  </thead>
  <tbody>
    <tr><th scope="row">Website</th><td class="n">7,2</td><td class="n">7,9</td><td class="n">+9,7%</td></tr>
    <tr class="is-key"><th scope="row">Ứng dụng di động</th><td class="n">5,4</td><td class="n">6,8</td><td class="n">+25,9%</td></tr>
    <tr class="is-total"><th scope="row">Tổng</th><td class="n">12,6</td><td class="n">14,7</td><td class="n">+16,7%</td></tr>
  </tbody>
</table>
```

**Comparison of options.** One column per option, one row per criterion, the recommended column marked with `class="is-pick"` on its header and cells (see Bảng 3 in the template, `table.data.options`). Two to four options; with more, shortlist first. Every cell is filled for every option, including the weak points of the recommended one.

**Next steps.** Columns: number, action, owner, date (`table.data.steps`). The action starts with a verb, the owner is one named person or role, the date is a date ("30/10/2026"), not "sớm" or "quý IV".

## 4. Charts

Rules, each with its reason:

- One message per chart, and the title states it. A chart with two messages is two charts.
- Direct labels: write the value on or beside each mark and the series name at the end of its line. A legend makes the eye travel back and forth.
- With direct labels, drop the y-axis and gridlines. Keep only the baseline.
- Bars start at zero, because their length is the value. A truncated bar chart exaggerates differences.
- A line chart may start above zero when the change would otherwise be invisible; say so in the note ("trục bắt đầu từ 15"). When zero fits without flattening the story, use it.
- One accent colour for the series or bars the message is about; everything else in grey.
- No 3D, gradients, shadows or dual axes. Each makes values harder to read or misleading.
- At most about 12 bars or 4 lines. Beyond that, group the rest as "Khác" or use a table.
- Time runs left to right at even intervals. A missing month is a gap, not skipped.
- Annotate the event that explains the shape (a price change, a launch) with a dashed line and a short label.

The template draws charts as inline SVG by hand, which suits up to about a dozen data points and keeps the file self-contained. Colours come from tokens through classes, so the chart follows the theme and prints correctly.

Computing a bar chart: choose a viewBox (600 wide), a baseline y and a scale. With baseline 205 and 150px for a maximum of 7,0, one unit is 21.43px; a value of 6,5 gives height 139.3 and `y = 205 - 139.3 = 65.7`. Compute every bar from the data with the same scale; do not eyeball them.

```html
<svg class="chart" viewBox="0 0 600 232" role="img" aria-labelledby="c1t c1d">
  <title id="c1t">Doanh thu theo tháng, tháng 7 đến tháng 9 năm 2026</title>
  <desc id="c1d">Tỷ đồng. Tháng 7: 5,8. Tháng 8: 6,1. Tháng 9: 6,5.</desc>
  <g class="muted"><rect x="60" y="80.7" width="80" height="124.3"/><rect x="260" y="74.3" width="80" height="130.7"/></g>
  <g class="key"><rect x="460" y="65.7" width="80" height="139.3"/></g>
  <line class="axis" x1="20" y1="205.5" x2="580" y2="205.5"/>
  <g class="v" text-anchor="middle"><text x="100" y="72">5,8</text><text x="300" y="66">6,1</text><text x="500" y="57">6,5</text></g>
  <g text-anchor="middle"><text x="100" y="225">Tháng 7</text><text x="300" y="225">Tháng 8</text><text x="500" y="225">Tháng 9</text></g>
</svg>
```

Classes: `.muted` (grey marks), `.key` (accent marks), `.axis` (baseline), `.guide` (dashed annotation line), `.line` and `.dot` (line chart), `.v` (value labels, in the strong ink), plain `text` (axis labels). The `<title>` and `<desc>` carry the data in words for screen readers.

A line chart is a `<polyline class="line" points="x,y x,y ...">` with one `<circle class="dot" r="4">` per point and a value label about 14px above each (see Hình 2 in the template).

For charts with many points or generated from a data file, use the project's charting tool and then apply the same rules: finding as title, direct labels, one accent, baseline at zero for bars. Export as SVG where possible; a PNG needs at least 2x resolution to print cleanly.

## 5. Key figures

A row of three numbers under the summary. Use it when three results summarise the period; two or four also work, five do not fit and stop being "key".

- Each has a label above (what it is), the value with its unit, and one line of comparison below (against the last period or the target). A number with no comparison cannot be judged.
- The same value appears in the body with its source. The row is a signpost, not the evidence.
- Colour at most one in the accent: the one the report is about (`class="is-key"`).
- Round for reading (18,4 tỷ đồng, not 18.412.350.000 đồng); the exact figure is in the table.

```html
<dl class="keyfigs">
  <div><dt>Doanh thu</dt><dd><span class="value">18,4<small>tỷ đồng</small></span><span class="delta">+14% so với quý II</span></dd></div>
  <div class="is-key"><dt>Biên lợi nhuận gộp</dt><dd><span class="value">31,2<small>%</small></span><span class="delta">−2,3 điểm so với quý II</span></dd></div>
  <div><dt>Đơn giao trễ</dt><dd><span class="value">6,8<small>%</small></span><span class="delta">mục tiêu: dưới 4%</span></dd></div>
</dl>
```

Write a change in a percentage as points ("giảm 2,3 điểm"), not as a percentage of a percentage, which readers misread.

## 6. Other figures: screenshots, diagrams, photos

- Same caption structure: label, a title that says what to notice, a note with source and date.
- Crop a screenshot to the part that matters and mark the spot with one outline in the accent colour.
- A diagram earns its place when it shows a relationship that prose makes tedious (a flow with branches, a timeline with overlaps). A box-and-arrow drawing of three steps in a row is a sentence.
- Every image has alt text that states what it shows. In print, images are at least 150 dpi at their printed size.
- Wrap it in `<figure>` so the print rule `break-inside: avoid` keeps image and caption together.

## 7. Sources and notes

- Every table and figure names its source and the date of the data in its note. "Nguồn: nội bộ" is not a source; name the system or document and the export date.
- A claim in the text that the reader might doubt gets a numbered note: `<sup><a href="#n1" id="r1">1</a></sup>`, with the note in the "Nguồn và ghi chú" list at the end (`<ol class="notes">`).
- For an external source give author or organisation, title, date and the URL. Link text is words, not the bare URL, because the print style prints the URL after the link.
- If a number was computed, the appendix shows the formula with the actual inputs ("46.900 × 60% × 3.500 = 98,5 triệu đồng"), so a reader can redo it.

## 8. Uncertainty: measured, estimated, assumed

Three kinds of number look the same on the page and are not:

| Kind | Meaning | How to write it |
| --- | --- | --- |
| Measured | Counted or read from a system of record | Plain, with source and date |
| Estimated | Computed from measured numbers and a model or a quote | "ước tính", "khoảng", with the method in the appendix |
| Assumed | Taken as given to make the estimate possible | "giả định", stated once in the text and listed in the notes |

- Label estimates and assumptions wherever they appear, including in the summary and in table cells, when treating them as measured could change the decision.
- Give a range when you have one ("80 đến 120 triệu đồng"); a single estimated figure looks more certain than it is. Do not write more digits than the estimate supports: "khoảng 100 triệu", not "98,53 triệu".
- State the limits of the data: sample size, response rate, the period covered, what was excluded.
- Missing data is written as missing, with who could supply it and whether the conclusion depends on it. Never fill a gap with a plausible number, and never present sample or placeholder data as real: a template's sample content is marked as sample on the page until every figure is replaced.
- Say what would change the conclusion ("nếu chạy thử giảm dưới 3.000 đồng mỗi đơn, phương án A không còn hơn phương án B").

## 9. Numbers in Vietnamese

- Decimal comma and thousands dot: 18,4 tỷ đồng; 46.900 đơn; 21.100 đồng. In an English report: 18.4 and 46,900. One convention per report.
- Units in words in running text (tỷ đồng, triệu đồng, đồng); "đ" or "VND" only in tight table headers, with the same choice throughout.
- Percent directly after the number: 14%. Negative values with a true minus sign (−2,3), not a hyphen.
- Dates as dd/mm/yyyy (09/10/2026) or "ngày 9 tháng 10"; periods as "quý III/2026".
- Keep the rounding consistent between summary, text, table and chart. If the table says 14,3% and the title says 14%, that is rounding; if the summary says 15%, that is an error.

## 10. Checks before the report leaves

1. Every table and figure: finding as title, unit, source, date.
2. Every total equals the sum of its rows as displayed, or the note explains the rounding.
3. Every percentage recomputed from the numbers shown.
4. Every number that appears more than once is the same everywhere.
5. Chart marks match the data: recompute two bars or points from the scale.
6. Every estimate and assumption is labelled; nothing is sample data.
7. Charts and tables look right in the rendered PDF: no clipped labels, no split rows.
