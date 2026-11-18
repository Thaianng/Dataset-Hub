# Compositions: one canvas, twelve skeletons

A page looks composed when three things hold: every section sits on the same canvas, each section takes a different arrangement from its neighbours, and exactly one element on the page is far larger than everything else. This file gives the canvas as numbers and twelve arrangements as working CSS. All twelve are built in `assets/compositions.html`, which was run at 320, 390, 820, 1440 and 1920px with no horizontal scroll; open it with `?only=<id>` to see one alone, and copy the rules under its comment.

`layout.md` explains why (hierarchy, grouping, pace). This file is what to type.

## Contents

1. The canvas
2. The calm rules
3. Choosing compositions for a page
4. First screens: stage-split, poster-plate, one-word, ledge
5. Sections: overlap-panel, figure-rows, index-rows, sticky-head, ruled-bento, rail, statement
6. The close: mast
7. Fitting a word to the width
8. Picture treatment and texture
9. Checks

## 1. The canvas

One block, used by every section. Change the values once for a project; do not improvise them per section.

```css
:root {
  --container: 84rem;                               /* 80 to 90rem; 1344px of content on a 1440px screen */
  --gutter: clamp(1.25rem, 4.4vw, 4rem);            /* 20px on a phone, 64px on a desktop */
  --gap: clamp(1rem, 2.2vw, 2rem);                  /* column gap, 32px on a desktop */
  --room: clamp(5rem, 3rem + 7vw, 9.5rem);          /* block padding of a section: 80px to 152px */
}
.wrap { width: 100%; max-width: var(--container); margin-inline: auto; padding-inline: var(--gutter); }
.cols { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); column-gap: var(--gap); }
section { padding-block: var(--room); }
@media (max-width: 52rem) {
  .cols { grid-template-columns: minmax(0, 1fr); }  /* one track, or twelve gaps overflow a phone */
  .cols > * { grid-column: 1 / -1 !important; }
}
```

| Thing | Desktop (1440) | Phone (390) |
| --- | --- | --- |
| Content width | 1216 to 1344px inside 64px gutters | 350px inside 20px gutters |
| Columns and gap | 12, 32px | 1 |
| Between sections | 120 to 176px (two `--room` paddings meeting; one when the ground changes) | 80 to 96px |
| Head block to its body | 48 to 64px | 32px |
| Hairline | 1px, the ink at full strength above a list, a tint between its rows | same |
| Radius | 0 everywhere, or 14 to 28px on pictures and panels with full pills on buttons; pick one | same |

The twelve-column grid collapses to a single `minmax(0, 1fr)` track on a phone. Leaving twelve tracks and only resetting `grid-column` keeps eleven gaps of 16px or more in a 350px box and pushes the page sideways; this was the one overflow found while building the showcase template.

Two edges matter most: the left edge of the container, which the brand in the navigation, every heading and the footer all share, and column 7 or 8, where right-hand blocks start. Large display type gets `margin-left: -0.03em` to `-0.05em` so the stem of its first letter lands on that left edge instead of its side bearing.

## 2. The calm rules

What makes the studied template sets read as designed is restraint around one loud thing.

1. **One oversize element per page.** A word, a figure, a price, the product itself, the name in the footer: 9 to 26rem, or fitted to the container. Everything else stays in the ordinary scale (h1 72 to 96px, h2 44 to 56px at 1440). Two oversize elements cancel each other.
2. **Display weight 300 to 600.** Size and tight tracking carry a headline; 800 and 900 are for condensed poster faces only.
3. **At most four type sizes on one screen**, each at least 1.3 times the next.
4. **Two inks and one accent.** Ink, a muted ink for secondary text, and a single accent that covers under a tenth of any screen. Fields change the ground, not the number of colours.
5. **Rules before boxes.** Group with a hairline and space; a card is for something independent and clickable. A bento is ruled, not a set of floating tiles.
6. **Quiet secondary text.** Leads at 18 to 20px in the muted ink, capped at about 30rem; labels at 13 to 14px, sentence case, no tracking.
7. **Room.** If a section feels weak, give it more space and less content before giving it more decoration.
8. **Depth by overlap.** A panel across the edge of a field, a picture off the side of the screen, a plate set into a photograph. No glow, no glass, no floating shapes.

## 3. Choosing compositions for a page

Pick one first screen, three to five different section compositions, and one close. Neighbours never share a skeleton, and the oversize element appears once.

| Page | A sequence that works |
| --- | --- |
| Product or service landing | `stage-split`, `statement`, `overlap-panel`, `index-rows`, `figure-rows`, `mast` |
| Brand, launch, place | `poster-plate` or `one-word`, `statement`, `rail`, `sticky-head`, `ruled-bento`, `mast` |
| Showpiece with a pinned scene | pinned scene as the first screens (see `motion-craft`), `statement`, `figure-rows`, `sticky-head`, `mast` |
| Portfolio, studio | `ledge`, `index-rows`, `rail`, `statement`, `mast` |

A pinned scroll scene replaces the first-screen composition; its still frame is usually a `poster-plate` or a `ledge`.

## 4. First screens

Each is one screen tall (`min-height: min(100svh, 56rem)`), with the headline, one sentence and the action visible at 1280x800.

**stage-split.** Copy on columns 1 to 5, the picture on 7 to 12 and off the right edge of the screen, so the page does not end in a boxed rectangle.

```css
.c-split .cols { min-height: min(100svh, 56rem); align-items: center; }
.c-split .copy { grid-column: 1 / span 5; display: grid; gap: 1.75rem; }
.c-split .plate { grid-column: 7 / -1; align-self: stretch; border-radius: 20px 0 0 20px;
  margin-right: calc(var(--gutter) * -1 - max(0px, (100vw - var(--container)) / 2)); }
```

The negative margin reaches the viewport edge at any width: the gutter plus whatever the centred container leaves outside it. `overflow-x: clip` on `html` and `body` is required.

**poster-plate.** One picture edge to edge; the words sit on a solid plate set into its lower corner, so contrast never depends on the photograph.

```css
.c-poster { position: relative; min-height: min(100svh, 56rem); display: grid; align-items: end; padding-block: 0; }
.c-poster > .picture { position: absolute; inset: 0; }
.c-poster .card { position: relative; background: var(--surface); padding: clamp(1.5rem, 3vw, 3rem); border-radius: 20px; max-width: 38rem; }
```

**one-word.** A single word fitted to the container (section 7), on a field, with the sentence, two facts and the action on one rule beneath. This is the oversize element; nothing else on the page may be large.

**ledge.** The headline alone in the middle of the wall; lead, facts and action share one hairline along the floor of the screen on columns 1 to 5, 7 to 9 and 10 to 12.

```css
.c-ledge .wrap { min-height: min(100svh, 56rem); display: grid; grid-template-rows: 1fr auto; }
.c-ledge h1 { align-self: center; max-width: 15ch; }
.c-ledge .floor { border-top: 1px solid var(--line); padding-top: 1.5rem; }
```

## 5. Sections

**Split head.** Most sections open with the heading on columns 1 to 7 and one supporting line on 9 to 12, bottom-aligned. It uses the width and replaces the centred heading block.

```css
.head { align-items: end; margin-bottom: clamp(2rem, 4vw, 4rem); }
.head h2 { grid-column: 1 / span 7; max-width: 16ch; }
.head p { grid-column: 9 / -1; }
```

**overlap-panel.** A dark field ends early and a panel (the real product screen, a photograph) sits across its lower edge. The field's bottom padding and the panel's negative top margin come from the same value.

```css
.c-overlap .top { padding-bottom: clamp(9rem, 22vw, 20rem); }
.c-overlap .panel { margin-top: calc(clamp(9rem, 22vw, 20rem) * -0.72); aspect-ratio: 16 / 8; border-radius: 20px;
  box-shadow: 0 30px 60px -30px rgb(22 24 29 / 0.35); }
```

**figure-rows.** The oversize figure on columns 1 to 6 with a one-line caption, ruled rows on 8 to 12. Only for a number that was supplied.

```css
.c-figure .big { grid-column: 1 / span 6; font-size: clamp(6rem, 17vw, 15.5rem); line-height: 0.86; letter-spacing: -0.05em; margin-left: -0.05em; }
.c-figure ul { grid-column: 8 / -1; border-top: 1px solid var(--ink); }
.c-figure li { display: grid; grid-template-columns: minmax(0, 1fr) auto; padding-block: 1.125rem; border-bottom: 1px solid var(--line); }
```

**index-rows.** Rows on columns 2 / 6 / 4: a short key, the name at item-title size, the facts. Three to twenty rows; baseline-aligned; a full-strength rule on top, tinted rules between.

**sticky-head.** Heading and action hold on columns 1 to 4 (`position: sticky; top: clamp(1.5rem, 12vh, 6rem)`) while four or more rows pass on 6 to 12. Sticky is switched off on phones. It fails silently if any ancestor has `overflow: hidden`; use `clip`.

**ruled-bento.** Five cells in spans of 7 + 5, then 4 + 4 + 4, parted by hairlines with no backgrounds. One cell is the lead; one may carry a mid-size figure. The first cell in each row has no left padding so its text stays on the container edge.

**rail.** Five or more items in one row that runs past the right edge with scroll snapping; the item width is chosen so the next one is cut off. Its inline padding matches the container so the first item starts on the shared left edge.

```css
.rail { display: flex; gap: var(--gap); overflow-x: auto; scroll-snap-type: x mandatory;
  padding-inline: max(var(--gutter), (100vw - var(--container)) / 2 + var(--gutter));
  scroll-padding-inline: max(var(--gutter), (100vw - var(--container)) / 2 + var(--gutter)); }
.rail > * { flex: 0 0 min(78vw, 26rem); scroll-snap-align: start; }
```

Give the rail `tabindex="0"`, `role="region"` and a label so it can be scrolled from the keyboard.

**statement.** A label on columns 1 to 3 and one sentence at heading size on 4 to 12, weight 300 to 500, about 28 characters a line. Once per page.

## 6. The close

**mast.** The closing heading and action on a field, then the name set as wide as the container and cut by the bottom edge of the page (`overflow: clip` on the section, `transform: translateY(0.1em)` on the word). If the page already has an oversize element, set the name at heading size instead.

## 7. Fitting a word to the width

A word can be sized so it always spans the container, at any viewport, with no script:

```css
.wrap { container-type: inline-size; }
.fit { --w: 2.36; font-size: calc(98cqi / var(--w)); line-height: 0.9; white-space: nowrap; font-variation-settings: "opsz" 96; }
```

`--w` is the width of the text in em at its tracking. Measure it once in the browser console and write the number in:

```js
const el = document.querySelector('.fit'), r = document.createRange();
r.selectNodeContents(el);
r.getBoundingClientRect().width / parseFloat(getComputedStyle(el).fontSize);
```

- Measure after the web font has loaded (`await document.fonts.ready`), with the final text and letter-spacing.
- A face with an optical-size axis gets wider at small sizes. Pin the axis (`font-variation-settings: "opsz" <max>`) on the fitted word, or it overflows on phones; this happened with Bricolage Grotesque before the pin.
- Vietnamese: a word whose capitals carry marks needs `padding-top: 0.12em` at a line-height under 1, or the marks are cut by the line box above.
- Keep it to one to three words. A fitted sentence is unreadably small on a phone.

## 8. Picture treatment and texture

- One treatment for every picture on the page: the same ratio family, the same radius, the same grade. Mixed ratios in one row are the fastest way to look assembled.
- To bring mismatched photographs into one palette, duotone them against a field: `filter: grayscale(1) contrast(1.15); mix-blend-mode: multiply;` on the image, the tint on its wrapper.
- Grain, when the subject is print or film: one fixed SVG `feTurbulence` layer at 5 to 8 percent opacity over the page, `pointer-events: none`. Never per section, never animated.
- A picture slot that has no picture yet is drawn as a labelled plate with its ratio and listed in the handover. It never ships as a gradient pretending to be an image.

## 9. Checks

- [ ] Every section uses `.wrap` and the same twelve columns; the navigation, headings and footer share one left edge.
- [ ] Exactly one element on the page is oversize.
- [ ] No two neighbouring sections share a skeleton; no more than one centred section on the page.
- [ ] `document.documentElement.scrollWidth === clientWidth` at 320, 390, 820, 1440 and 1920px.
- [ ] On a phone, grids are one track and the fitted word still fits its container.
- [ ] Section spacing comes from `--room` only; no section has a one-off margin.
