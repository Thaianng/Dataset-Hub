# Typography

Type carries most of a page's personality and nearly all of its information. Decide it early, in the plan, and set the real headline and a real paragraph in each candidate before choosing. A face's name, reputation or association with the subject ("books want a serif", "tech wants a mono") is not a reason; what the words look like is.

## Contents

1. Choosing faces
2. Faces worth knowing, and where to get them
3. Vietnamese and other languages with stacked marks
4. The scale
5. Setting display type
6. Setting body text
7. Labels, captions and small text
8. Numbers and data
9. Loading fonts
10. Checks

## 1. Choosing faces

**How many.** One family or two. One family at two or three weights is a complete system and is usually right for product UI. Two families must be clearly different (a serif with a sans, a condensed display with a plain text face); two similar sans faces read as a mistake. A third family is allowed for exactly one job: code, a column of figures, or a wordmark.

**Roles.** Name what each face does before using it: display (headlines), text (paragraphs, UI), and optionally mono (code and tabular figures). Labels, captions, table heads and navigation are the text face, a step smaller; they are not a third voice.

**Weights.** Three at most across the page, chosen far apart so the difference is visible: 400 with 700, or 300 with 800. A 400 beside a 500 does not make a hierarchy.

**By kind of surface.**

| Surface | Display | Text |
| --- | --- | --- |
| Marketing page | A face with a point of view; this is where the personality lives | A quiet, well-drawn workhorse |
| Product UI | Same family as text, heavier | One workhorse sans; a system stack is acceptable |
| Reading page | May be the text family or a contrasting sans | A face drawn for long reading, serif or sans |

**Classes of display face and what they do.** Pick the class the idea calls for, then two or three faces from it.

| Class | Effect | Risk |
| --- | --- | --- |
| Roman serif (old-style, transitional) | Literate, calm, trustworthy | Slides into the warm bookish default |
| High-contrast serif (didone) | Fashion, luxury, drama | Thin strokes vanish at small sizes; needs 40px and up |
| Slab serif | Sturdy, friendly, a little industrial | Heavy in long headings |
| Grotesque sans | Neutral authority | Invisible if it is also the default face |
| Geometric sans | Modern, friendly, simple | Reads as "startup"; poor in long text |
| Humanist sans | Warm, readable | Can feel bland at display size |
| Condensed and heavy | Posters, sport, events; fits long words large | Shouty; needs short lines |
| Rounded | Play, children, approachability | Childish where trust matters |
| Mono as display | Tools, terminals, archives | A costume unless the subject really is code |

**Pairing rules that hold up.**

- Contrast in structure, agreement in proportion: pair faces with similar x-height and width so they sit on the same line comfortably.
- A characterful display face wants a plain text face. Two characters compete.
- A serif text face with a sans for UI labels is the classic reading-page pairing; the reverse (sans text, serif display) suits marketing.
- Superfamilies (a sans, serif and mono drawn together) pair safely and often too safely; fine for product UI and docs.
- If the display face lacks a weight, a figure style or a language the page needs, it is the wrong face. Check before committing.

## 2. Faces worth knowing, and where to get them

**The reflexes.** These are good faces that a model reaches for first, so on a page meant to have a voice they read as unchosen. Use them when the project already uses them, when the user asks, or as a body face.

- First wave: Inter, Roboto, Open Sans, Lato, Poppins, Montserrat, Raleway, Nunito, Source Sans, Work Sans, DM Sans, Arial, Helvetica; Merriweather, Lora and Georgia for body serif; Courier New.
- Second wave, now equally common: Playfair Display, Cormorant Garamond, Fraunces, Instrument Serif, DM Serif Display, Space Grotesk, Space Mono, Syne, Bebas Neue, Unbounded, Outfit, Plus Jakarta Sans, Geist, Instrument Sans, IBM Plex as a display voice.

**Sources.**

- Google Fonts: free, open licences, a CDN, and self-hostable. The default source.
- Fontshare: free for commercial use, foundry quality, one stylesheet link (`https://api.fontshare.com/v2/css?f[]=<family>@<weights>&display=swap`). Few of its faces cover Vietnamese; check.
- Commercial foundries: only when the user confirms a licence, and then self-host.
- Prefer variable fonts: one file, every weight, and often width and optical size axes.

**Starting points by class** (Google Fonts unless marked FS for Fontshare). These are less worn than the reflex list; they are a start, not a menu.

| Class | Display candidates |
| --- | --- |
| Roman serif | EB Garamond, Alegreya, Piazzolla, Castoro, Cardo, Gelasio, Petrona; Gambetta (FS) |
| High-contrast serif | Libre Bodoni, Gloock, Rozha One, Abril Fatface; Erode, Melodrama (FS) |
| Slab serif | Hepta Slab, Aleo, Bitter, Montagu Slab, Arvo; Bespoke Slab (FS) |
| Grotesque sans | Hanken Grotesk, Familjen Grotesk, Commissioner, Reddit Sans, Radio Canada, Rethink Sans; Clash Grotesk, Switzer, General Sans (FS) |
| Geometric sans | Lexend, Afacad, League Spartan, Epilogue; Satoshi (FS) |
| Humanist and rounded | Inclusive Sans, Nunito Sans, Wix Madefor, Varela Round, Quicksand |
| Condensed and heavy | Archivo (width axis), Big Shoulders, Barlow Condensed, Saira Condensed, Anton, Alumni Sans, Antonio, Teko; Clash Display (FS) |
| Expressive variable | Bricolage Grotesque, Anybody, Roboto Flex, Shantell Sans |
| Mono as display | Chivo Mono, Red Hat Mono, Sometype Mono, Fragment Mono |

Body text, sans: Hanken Grotesk, IBM Plex Sans, Public Sans, Manrope, Figtree, Onest, Chivo, Albert Sans, Archivo, Be Vietnam Pro. Body text, serif: Literata, Source Serif 4, Newsreader, Spectral, Crimson Pro, EB Garamond, Piazzolla. Mono for code and figures: JetBrains Mono, IBM Plex Mono, Geist Mono, Chivo Mono, Source Code Pro, Inconsolata.

## 3. Vietnamese and other languages with stacked marks

Vietnamese sets two marks on one vowel (ầ, ễ, ộ, ữ), and many otherwise good faces do not include those glyphs. When a glyph is missing the browser borrows it from a fallback font and the word shows in two faces, which is the most visible typographic fault a Vietnamese page can have.

- **Check coverage before choosing.** On Google Fonts the family must list the `vietnamese` subset. Test with a line that stacks marks: "Những đường nét ấy được vẽ lại từ thế kỷ mười tám."
- **Faces that cover Vietnamese** (confirm on the specimen page, since families are updated). Sans: Be Vietnam Pro, Hanken Grotesk, Public Sans, IBM Plex Sans, Manrope, Commissioner, Familjen Grotesk, Reddit Sans, Radio Canada, Wix Madefor, Lexend, Epilogue, Afacad, Inclusive Sans, Nunito Sans, Mulish, Chivo, Archivo, Barlow, Saira, Encode Sans, Bricolage Grotesque, Anybody, Geist, Mona Sans, Space Grotesk, Plus Jakarta Sans, Inter. Serif: Literata, Source Serif 4, Newsreader, Spectral, Crimson Pro, EB Garamond, Alegreya, Piazzolla, Gelasio, Petrona, Vollkorn, Lora, Merriweather, Playfair Display, Cormorant, Fraunces, Libre Bodoni, Roboto Serif, Noto Serif. Slab: Hepta Slab, Aleo, Bitter, Montagu Slab, Roboto Slab. Condensed: Big Shoulders, Barlow Condensed, Saira Condensed, Archivo Narrow, Anton, Alumni Sans, Oswald. Mono: JetBrains Mono, IBM Plex Mono, Geist Mono, Chivo Mono, Space Mono, Source Code Pro, Inconsolata, Roboto Mono.
- **Faces that do not** (Google Fonts catalogue, November 2026): Poppins, Lato, Bebas Neue, Figtree, Instrument Sans, Instrument Serif, Sora, Outfit, Urbanist, DM Sans, DM Serif Display, Syne, Rubik, Jost, Red Hat Display, Bodoni Moda, Abril Fatface, Zilla Slab, Six Caps. Onest, often listed as missing, does cover Vietnamese. Lists go stale: run `node scripts/font-coverage.mjs "<Family>"` for the face you intend to use, and see `type-library.md` for pairings already checked.
- **Line-height.** Stacked marks need vertical room. Keep display line-height at 1.15 or more (1.2 for capitals with marks), and body at 1.6 or more. A heading set at 1.0 that looks crisp in English will collide in Vietnamese.
- **No tight tracking on small text**, and no all-caps for long strings: capitals with double marks are hard to read and tall.
- **Request the subset** when using the Google Fonts CSS API: add `&subset=vietnamese` on old-style links; with `css2` the right files load by `unicode-range`, but self-hosted files must be the Vietnamese or full build.
- **Set `lang="vi"`** so hyphenation, quotation marks and screen readers behave.
- **Fallback stack** should also cover Vietnamese: `system-ui, "Segoe UI", Roboto, "Noto Sans"` do.

The same checks apply to any script beyond basic Latin: confirm the glyphs, give the marks room, set `lang`.

## 4. The scale

A scale is a small set of sizes with visible jumps between them, each tied to a role. Arbitrary values (17px here, 22px there) are what make a page look assembled.

**Marketing and reading pages** use a wide range, fluid at the top:

| Role | Size at 1440px | CSS |
| --- | --- | --- |
| Display (the `h1`) | 64 to 96px | `clamp(2.25rem, 1.2rem + 4.6vw, 4.75rem)`, raise the cap for a short poster head |
| Section head (`h2`) | 40 to 56px | `clamp(1.75rem, 1.2rem + 2.2vw, 3rem)` |
| Item title (`h3`) | 22 to 28px | `1.5rem` |
| Lead | 19 to 22px | `1.1875rem` |
| Body | 16 to 18px | `1rem` |
| Label, caption | 13 to 14px | `0.875rem` |

The display head is about one and a half times the section head, and the section head about twice the item title. A section head under 40px on a wide marketing page is the commonest reason a page looks unfinished. Hierarchy beyond these steps comes from weight and colour, not more sizes.

**Product UI** uses a tight, fixed scale: 12, 13 or 14 (UI text), 16, 20, 24, 30. Ratio 1.125 to 1.2. No fluid sizing, because a heading that shrinks inside a panel looks broken, and people use tools at a consistent zoom.

**Rules for both.**

- Sizes in `rem` so the user's browser setting scales everything. Never disable zoom.
- `clamp()` always has a `rem` term in the middle, not `vw` alone, so zooming still works.
- Count the characters in the headline before setting its size: up to about 20, full display size; 21 to 50, display; 51 to 90, one step down or broken at a phrase; more than 90, rewrite it.
- Cap display type: past roughly 6rem most faces need custom tracking, and the first screen stops fitting.

## 5. Setting display type

- **Tracking gets tighter as size grows.** About -0.02em to -0.04em for a regular-width face at display size; 0 to -0.015em for condensed or very heavy faces. Stop before letters touch. Body stays at 0.
- **Line-height gets tighter as size grows.** 1.0 to 1.15 for display, 1.15 to 1.25 for section heads. Uppercase lines that can wrap need at least 1.0. See section 3 for Vietnamese.
- **Measure on the element.** Give headings a `max-width` in `ch` (about 20ch for `h1`, 30ch for `h2`) so they break where intended, not wherever the container ends.
- **Balance the wrap.** `text-wrap: balance` on headings; `overflow-wrap: break-word` and `min-width: 0` on large headings so a long word cannot push the page sideways.
- **Break by hand only between phrases**, and check the break at 390px, where it often lands badly.
- **One weight, one style, one colour** per heading. Stress with a line break or a second line at a second size, not an italic or coloured word. A whole second line in the italic of the same face is a line break with a voice, and is fine once per page; a single italic word is the tell.
- **Display weight 300 to 600.** Size and tight tracking carry a headline. Keep 700 and above for condensed poster faces.
- **Let type be the image** when the page is about words. A headline at poster scale across the full grid is a legitimate first screen.
- `font-optical-sizing: auto` on faces with an optical size axis, and `font-synthesis: none` so the browser never fakes a bold or italic.

```css
h1 {
  font: var(--weight-head) var(--text-3xl)/1.08 var(--font-display);
  letter-spacing: -0.03em;
  max-width: 18ch;
  text-wrap: balance;
  overflow-wrap: break-word;
  min-width: 0;
  font-synthesis: none;
}
```

## 6. Setting body text

- **Size.** 16px minimum; 17 to 19px for a reading page; serifs usually need one step more than sans to look the same size.
- **Measure.** 45 to 75 characters per line; 60 to 70 is the comfortable middle. Set `max-width: 66ch` on the text, not the page. On phones the measure falls to 35 to 45 characters, which is fine.
- **Line-height.** 1.5 to 1.65 for UI and marketing copy, 1.65 to 1.75 for long reading. Wider lines need more; serif text slightly more than sans.
- **Paragraphs.** Space between them (about 0.75 to 1 line), or a first-line indent, never both.
- **Alignment.** Left-aligned, ragged right. Justify only with `hyphens: auto` and a correct `lang`, and only in a wide column.
- **Light text on dark** looks heavier and tighter: add a little line-height, a hint of tracking (0.01em), or drop the weight slightly if the family allows.
- **Emphasis.** Italic for emphasis and titles, bold for terms a scanner must find. Not colour, not underline (underline means link).
- **Links in text** are underlined, with `text-underline-offset: 0.15em` to `0.2em` and a thickness of 1 to 2px.
- **Never** all-caps body text, letter-spacing on paragraphs, or text under 16px for anything meant to be read through.
- `text-wrap: pretty` on paragraphs avoids a stranded last word where the browser supports it.

## 7. Labels, captions and small text

- The text face, one step smaller (13 to 14px), sentence case, no letter-spacing, in the secondary ink.
- 12px is the floor, for dense table meta only; nothing functional below 11px.
- Uppercase belongs to a wordmark, an acronym, or a display voice that is uppercase throughout. If capitals are used, track them slightly (0.02 to 0.04em) and keep them to a word or two.
- Table heads are labels: sentence case, one weight heavier than cells, never wrapping.
- Truncate with an ellipsis only where the full text is reachable (a tooltip, an expand); prefer wrapping.

## 8. Numbers and data

- `font-variant-numeric: tabular-nums` on anything that lines up or updates: tables, prices in a list, timers, counters. Otherwise digits jiggle and columns do not align.
- Right-align numeric columns; align decimals.
- Keep a number with its unit: a non-breaking space (`&nbsp;`) between them, or `white-space: nowrap`.
- A large figure is display type: same face and tracking rules as a headline, with its unit smaller beside it.
- If the text face has no tabular figures, set columns of figures in the mono face and nothing else.

## 9. Loading fonts

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Hanken+Grotesk:wght@400;700&family=Literata:opsz,wght@7..72,400&display=swap">
```

- Load only the weights and styles used. Each extra weight is a download.
- `display=swap` (or `font-display: swap` in `@font-face`) so text is never invisible.
- Give every stack a fallback of the same build: a grotesque falls back to `system-ui`, a serif to Georgia, a mono to `ui-monospace`.
- Reduce the jump when the web font arrives by matching the fallback's metrics:

```css
@font-face {
  font-family: "Literata Fallback";
  src: local("Georgia");
  size-adjust: 104%;
  ascent-override: 92%;
  descent-override: 24%;
  line-gap-override: 0%;
}
:root { --font-body: "Literata", "Literata Fallback", Georgia, serif; }
```

  Tune the four numbers by overlaying the two faces until the lines break in the same places; the values above are an example, not constants.
- Self-host for production when privacy or offline use matters: download the `woff2` files, write `@font-face` with `unicode-range` kept, and preload only the one file used above the fold.
- If the italic is used, load the italic. A synthesised slant is visible.

## 10. Checks

Answer each from the rendered page, not from the CSS.

- Cover the words: can display, section head, body and label be told apart by shape alone?
- Is the body 16px or more with lines of 45 to 75 characters at desktop width?
- Does the longest real headline fit at 390px without overflow or a stranded word?
- Are there at most two families (plus mono) and three weights?
- Do stacked Vietnamese marks have room, and are all glyphs from one face?
- Do figures in columns align?
- Does the page still read at 200% zoom?
- Does the text appear immediately on a slow connection, and how far does it jump when the font loads?
