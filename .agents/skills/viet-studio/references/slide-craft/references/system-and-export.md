# System and export

Read this when retheming a copy of `assets/deck.html`, changing its fonts, drawing a chart, placing images, exporting to PDF or images, or when the user wants the deck in PowerPoint or Google Slides.

## Contents

1. The grid, in numbers
2. The type scale
3. Changing colours
4. Changing fonts
5. Chart rules
6. Image rules
7. Notes and builds
8. Rendering slides, the contact sheet and PDF
9. PowerPoint and Google Slides

## 1. The grid, in numbers

Everything in the template is written as `calc(N * var(--u))`, where N is pixels on a 1920 by 1080 slide and `--u` is one such pixel at the current size. Write new rules the same way, so the slide scales as a whole on any screen and prints at exactly 1920 by 1080.

| Line | Position on a 1920 by 1080 slide | Token |
| --- | --- | --- |
| Left and right margins | x 120 and x 1800 (content width 1680) | `--margin-x` |
| Section label (kicker) | top at y 88 | `--margin-top` |
| Title | top at y 140, up to two lines, row ends at y 340 | `--row-kicker`, `--row-title` |
| Body | y 340 to y 952 (612 tall) | `--margin-bottom` |
| The shared rule | y 436: the top rule of figures, columns, steps, tables and asks | `--body-drop` |
| Footer and slide number | baseline about y 1030 | drawn by `.slide::before` and `::after` |
| Image frame | x 1040 to 1920, full height | `.frame` |

Spacing uses one unit of 8: the `--space-1` to `--space-7` tokens are 8, 16, 24, 32, 48, 64 and 96. Use a token for every gap; a gap of 37 is a mistake someone will see when they flip between slides.

Columns: figures and steps divide the 1680 width equally with a 64 gap (three figures are 517 wide each); the comparison is two columns with a 96 gap; the image layout gives the text 800 and the picture 880.

## 2. The type scale

| Role | Size at 1920 | Points on a 13.33in slide | Token | Face and weight |
| --- | --- | --- | --- | --- |
| Label: kicker, footer, axis, table head, source | 24 | 12 | `--text-sm` | sans 400 or 500 |
| Body: table cells, list lines, figure captions | 32 | 16 | `--text-md` | sans 400 |
| Lead: the sentence beside a number, step names, asks | 44 | 22 | `--text-lg` | sans 400, or display 400 for step names and asks |
| Title of a content slide; quote | 64 | 32 | `--text-2xl` | display 400 |
| Display: cover, divider, statement | 96 | 48 | `--text-3xl` | display 360 |
| Figure: key figures, comparison values | 144 | 72 | `--text-fig` | display 340 |
| The one oversize number | 480 | 240 | `--text-num` | display 300 |

- Each step is about 1.4 times the one below, so two sizes are never mistaken for each other. Do not add a size in between.
- At most four of these on one slide. The sample's densest slide uses label, body, title and figure.
- 24 is the floor. On a projector in a meeting room, text under 24 at 1920 is lost from the back rows; on a call, on a laptop screen shared at reduced size, it is lost for everyone.
- Line height is 1.14 for titles and display text and 1.4 for body. Vietnamese stacks marks above and below letters (ễ, ộ, ự), and anything tighter makes two lines collide.
- Titles are sentence case. Capitals at display size need more line height for Vietnamese and read slower.
- Tracking tightens with size: 0 for label and body, -0.02em for titles, -0.03 to -0.045em for display and numbers.

## 3. Changing colours

All colour lives in two blocks at the top of the file: the light tokens on `:root`, and the dark tokens, which serve both the dark theme and, inside the light theme, the three structural layouts (title, section, close). The names are the same as the kit's `base.css`, so a palette from `design-tokens` or a theme from `ui-craft` drops in by name.

| Token | Role on a slide | Sample (light / dark) |
| --- | --- | --- |
| `--bg` | slide ground | #f4f4f0 / #12161f |
| `--surface`, `--sunken` | panels; the image frame | #fbfbf8, #e7e8e3 / #1a1f2b, #0b0e14 |
| `--ink` | titles, figures, anything that must be read | #12161f / #f1f2ee |
| `--ink-2` | secondary text | #474d5a / #b9bfcb |
| `--ink-3` | labels, footer | #666c78 / #8d94a3 |
| `--line`, `--line-strong` | hairlines; structural rules and the grey chart series | #d5d7d2, #7f8590 / #2b3140, #6b7384 |
| `--accent` | the thing on this slide to look at | #2443c9 / #9db0ff |

Rules when changing them:

1. Keep two inks and one accent. A second accent turns "look here" into "look everywhere".
2. Check contrast after any change: `--ink` and `--ink-2` at least 7:1 on `--bg`, `--ink-3` at least 4.5:1, `--accent` at least 4.5:1 because it colours text and numbers, `--line-strong` at least 3:1 because it draws a chart series. The sample's values measure 16.4, 7.7, 4.8, 7.0 and 3.4 in light, and 16.1, 9.8, 5.9, 8.7 and 3.8 in dark. A projector washes colours out, so do not aim for the minimum.
3. Take the accent from the subject or the organisation's brand colour, and change both the light and the dark value: a brand colour dark enough for a light ground is usually too dim on a dark one.
4. A deck that should be dark throughout sets `data-theme="dark"` on `<html>`. A deck that should be light throughout, including cover and dividers, removes `.slide--title, .slide--section, .slide--close` from the dark token selector.
5. Never set a colour on a single slide. If one slide needs a warning colour (a red figure for a loss), use `--err` and use it for that meaning on every slide.

## 4. Changing fonts

The sample pairs Fraunces (display) with Be Vietnam Pro (text). Both cover Vietnamese. To change them, edit `--font-serif` or `--font-sans` and `--font-display`, the Google Fonts link, and `--weight-head`.

- Two families at most. One family is fine: set `--font-display: var(--font-sans)` and `--weight-head: 600` for an all-sans deck, which suits technical talks and product reviews.
- The face must have Vietnamese glyphs, or every accented vowel falls back to another typeface in the middle of a word. Faces that are safe on Google Fonts include Be Vietnam Pro, Inter, Inter Tight, Manrope, Hanken Grotesk, IBM Plex Sans, Source Serif 4, Fraunces, Newsreader, Noto Serif Display and Playfair Display. Poppins, Lato, DM Sans, Outfit, Sora and Bebas Neue have no Vietnamese subset there. The `ui-craft` skill has the full list and a coverage script.
- Keep the fallback stack after the family name. The deck must still read when the font request fails (a meeting room with no network), and the stack names faces that cover Vietnamese.
- Display weight 300 to 600. A thin high-contrast serif under 60px loses its hairlines on a projector; keep such faces for the title sizes and up, and keep body text in the sans.
- After a change, render the cover and one content slide and read every accented letter in "Tổng kết quý III: tăng trưởng, rủi ro và đề xuất". In the browser console, `[...document.fonts].filter(f => f.status === "loaded").map(f => f.family)` must list each family.
- Presenting offline: open the deck once while online so the fonts are cached, or export to PDF, which embeds them.

## 5. Chart rules

A chart on a slide is read in about five seconds, from several metres away. Draw it for that.

1. Write the finding first; it is the slide title. Then draw only what supports it.
2. Pick the form by the message: change over time is a line, comparison between a few items is horizontal bars sorted by value, share of a whole is one stacked bar or the big-number layout (not a pie with more than two slices), a relationship is a scatter with the one point that matters labelled.
3. One series in `--accent`, the rest in `--line-strong`. The same series keeps its colour on every slide.
4. No legend: write the series name at the end of its line or on its bar. No gridlines. One axis line. Label the first and last values, and any turning point, directly; then the value axis can go.
5. Text inside the chart is 24 or larger, at most about 12 labels, numbers rounded and in the audience's format (38.300 and 4,6 in Vietnamese; 38,300 and 4.6 in English).
6. Mark an event with one dashed vertical line and a short label, as the sample does for "Tháng 7".
7. Six to eight points per line and five to seven bars are plenty. More data belongs in a document.
8. Give the `<svg>` a `<title>` and a `<desc>` that states the finding with its numbers, so the slide still makes sense read aloud or in a PDF.
9. Bars start at zero. A line chart may start above zero only when the title is about the change and the axis says so.

In the template the chart's viewBox is `0 0 1680 612`, the body area in slide pixels, so coordinates and font sizes are slide pixels. To plot a value v on a scale from 0 to max between y 520 (bottom) and y 40 (top): `y = 520 - v / max * 480`.

## 6. Image rules

- One treatment for the whole deck: full-bleed, or the `.frame` on the right. Same crop logic, no rounded corners on one and square on another, no drop shadows.
- Supply at least 880 by 1080 for the frame and 1920 by 1080 for full-bleed. An upscaled picture looks worse on a projector than on the laptop it was checked on.
- Crop to the subject. A screenshot of a whole application at slide size has unreadable text; crop to the one panel the title talks about.
- Photographs of real people, products and places beat stock pictures; a slide with no picture beats a slide with a decorative one.
- Every `<img>` has an `alt` that says what the picture shows.
- Embedding: keep images next to the HTML file, or inline them as `data:` URIs when the deck must stay one file. Compress to under about 400 KB each (JPEG or WebP at 1920 wide), so the deck loads instantly when presenting.

## 7. Notes and builds

- Notes are `<aside class="notes">` inside the slide: two to four sentences of what to say, any number that backs the claim, and where the detail lives. N shows them in a panel on the presenter's screen; on a projector that mirrors the screen the room sees the panel too, so glance and close.
- To print slides with notes, add `class="print-notes"` to `<html>` before exporting. Each page becomes 1920 by 1500 with the notes under the slide. This is the handout for people who were not in the room.
- A build is `data-step="N"` on any element. It is hidden only when the slide is reached by moving forward; arriving by address, moving backwards, the overview and print show everything, so a PDF never has half-built slides.
- Use builds for steps the speaker walks through, at most four on a slide, and never to reveal bullet points one by one out of habit.

## 8. Rendering slides, the contact sheet and PDF

The address selects what is shown: `deck.html#5` is slide 5 with every build visible, `deck.html#overview` is the grid of all slides. With any Chromium-based browser on the command line (the binary may be called `chromium`, `chromium-browser`, `google-chrome` or `chrome`):

```bash
DECK="file:///absolute/path/to/deck.html"

# one slide as a 1920 by 1080 PNG
chromium --headless --hide-scrollbars --window-size=1920,1080 --virtual-time-budget=3000 \
  --screenshot=slide-05.png "$DECK#5"

# contact sheet: four slides per row; the sample has four rows; add about 280 to the height for each further row
chromium --headless --hide-scrollbars --window-size=1920,1300 --virtual-time-budget=3000 \
  --screenshot=sheet.png "$DECK#overview"

# PDF, one 1920 by 1080 page per slide
chromium --headless --no-pdf-header-footer --virtual-time-budget=3000 \
  --print-to-pdf=deck.pdf "$DECK"
```

`--virtual-time-budget` gives the web fonts time to load before the capture. Add `--no-sandbox` only inside a container that needs it. To render every slide, loop the first command over 1 to the slide count that `scripts/deck-lint.mjs` reports. With Playwright or Puppeteer the same three steps are: set the viewport to 1920 by 1080, go to each address, wait for `document.fonts.ready`, take a screenshot; and for the PDF call the page's PDF function with CSS page size preferred and backgrounds on.

By hand: open the deck, press Ctrl or Cmd + P, choose "Save as PDF", margins "None", and turn on background graphics.

Check after export: the page count equals the slide count; the dark slides are dark (backgrounds were printed); fonts are the deck's and not a fallback; no slide is split across two pages. A PDF page is 1440 by 810 points, which is 1920 by 1080 CSS pixels.

## 9. PowerPoint and Google Slides

This skill produces an HTML deck and a PDF. When the user needs an editable .pptx or a Google Slides file, the storyline, the word budgets and the visual system all still apply, but writing the file itself needs a pptx tool or skill and is outside this skill. Hand that tool the outline, the per-slide content and the mapping below, then render its output to images and review it as in step 9 of the workflow.

**Slide size.** PowerPoint widescreen is 13.333 by 7.5 inches (960 by 540 points), so one template pixel is half a point. Google Slides widescreen is 10 by 5.625 inches (720 by 405 points), so one template pixel is 0.375 points.

| Role | Template px | PowerPoint pt | Google Slides pt |
| --- | --- | --- | --- |
| Label | 24 | 12 | 9 |
| Body | 32 | 16 | 12 |
| Lead | 44 | 22 | 16.5 |
| Title | 64 | 32 | 24 |
| Display | 96 | 48 | 36 |
| Figure | 144 | 72 | 54 |
| Oversize number | 480 | 240 | 180 |

| Guide | Template px | PowerPoint inches |
| --- | --- | --- |
| Left and right margins | 120 | 0.83 |
| Title top | 140 | 0.97 |
| Body top | 340 | 2.36 |
| Shared rule | 436 | 3.03 |
| Body bottom | 952 | 6.61 |

**Master and layouts.** Build the system once in the slide master, never slide by slide:

- One master with the footer text, the slide number, the kicker placeholder and the title placeholder at the positions above. Guides at the five lines of the table.
- Twelve layouts under it, named as in this skill (Title, Section, Statement, Number, Figures, Chart, Compare, Process, Image, Quote, Table, Close). Title, Section and Close use the dark background. Each layout has placeholders only for what it holds, so pasted content takes the right size.
- Every slide is made from a layout. Text boxes drawn by hand on a slide are how positions start to drift.

**Theme fonts and colours.** Set the heading font to the display face and the body font to the text face in the theme, so no slide names a font. Set the theme colours so that charts and shapes pick them up by default: Dark 1 `--ink`, Light 1 `--bg`, Dark 2 `--ink-2`, Light 2 `--sunken`, Accent 1 `--accent`, Accent 2 `--line-strong`, and the remaining accents to greys, so a new chart never arrives in six colours.

**Fonts on other machines.** A .pptx shows the theme fonts only where they are installed. Either embed the fonts when saving (an option in PowerPoint on Windows), or choose faces that ship with the system and cover Vietnamese (Times New Roman, Georgia, Arial, Segoe UI, Calibri, Cambria), or send the PDF alongside. Google Slides offers Google Fonts in its font menu, so Fraunces and Be Vietnam Pro can be used there directly.

**What does not carry over.** The keyboard overview, the address per slide and the `data-step` builds are features of the HTML file. In PowerPoint a build is an Appear animation on click, one per step, with no other effect; the notes go in the notes pane.
