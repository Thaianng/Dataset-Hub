# Layout and spacing

Layout turns priority into position: what is read first, what belongs together, how much room each thing gets. A page looks made when every screen holds one idea at the right size and edges line up from the navigation to the footer. It looks generated when the same box is repeated at the same gap all the way down.

Numbers below are for a 1440x900 desktop viewport unless stated. Product UI has its own density rules in `page-types.md`.

## Contents

1. Hierarchy
2. The container and the grid
3. The spacing scale and rhythm
4. Grouping without boxes
5. The first screen
6. Sections
7. Compositions
8. Density
9. Responsive behaviour
10. CSS that prevents the common breakages
11. Checks

## 1. Hierarchy

Decide the reading order before placing anything: first, second, third. Then make the order visible with more than one cue.

- **Tools, in order of strength:** size, weight, position (top and left read first), contrast, space around the element, colour. Size alone is the weakest plan; combine two or three.
- **One primary per view.** One dominant element, one primary action. If two things compete, one of them is wrong.
- **The squint test.** Blur the screenshot or step back until the words are unreadable. The primary element, the secondary one and the main groups should still be identifiable, in order. If the page is an even grey texture, the hierarchy is missing.
- **Three levels are enough.** Primary, secondary, quiet. A fourth level is usually a sign that two things should be merged or one removed.
- **De-emphasise to emphasise.** Making the important thing louder has a ceiling; making the rest quieter (smaller, lighter ink, less space) does not.
- **Alignment is hierarchy too.** A strong left edge shared by the navigation, the headline and every section head organises the page more than any divider. Centre only over symmetric compositions, and never have more centred heading groups than left-aligned ones.

## 2. The container and the grid

**One container, centred and capped.** Pick one maximum width for content and use it everywhere: 80 to 90rem (1280 to 1440px) for marketing pages, 72rem when the page is mostly text, with gutters that grow with the viewport to 64px. The canvas block and twelve section skeletons built on it are in `compositions.md`. At 1920px the content stays the width it was at 1440; the margins take the extra. A layout that keeps stretching, or gains columns, on a wide screen is the mark of an unbounded template.

```css
.container {
  width: 100%;
  max-width: var(--container);      /* 80rem to 90rem */
  margin-inline: auto;
  padding-inline: var(--gutter);    /* clamp(1.25rem, 4.4vw, 4rem) */
}
```

**Section and container are different elements.** The outer `section` owns the background and the vertical padding. The inner `.container` owns the width and horizontal padding only. Writing `padding` shorthand on the container silently zeroes the vertical rhythm; this is the commonest layout bug in generated CSS.

**Twelve columns** inside the container, with a 24 to 32px gap, give halves, thirds, quarters and the uneven splits (5 and 7, 4 and 8) that keep a page from looking mechanical. Place every section's parts on the same columns so their edges agree.

```css
.grid { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: var(--space-6); }
.head { grid-column: 1 / span 5; }
.body { grid-column: 7 / span 6; }
```

- Use CSS Grid for page structure and two-dimensional arrangements, Flexbox for a single row or column inside a component.
- `minmax(0, 1fr)`, not bare `1fr`, on any track that holds an image, a table, code or a long word. Bare `1fr` cannot shrink below its content and pushes the page sideways.
- Text never fills twelve columns. Running text is capped by its measure (45 to 75 characters) regardless of the grid.
- Full-bleed bands change the background edge to edge and keep the container inside them.
- For collections of unknown length, `repeat(auto-fill, minmax(16rem, 1fr))` avoids breakpoints; check that the last row does not leave a single orphan, and change the minimum if it does.

## 3. The spacing scale and rhythm

**A scale, not a habit.** Use a fixed set of steps on a 4px base and nothing else: 4, 8, 12, 16, 24, 32, 48, 72, then a fluid step of roughly 72 to 128px for the space between sections. An 8-only scale lacks the 12 and 20 that controls need; a free-for-all of 13, 18 and 22 is what drift looks like. Two or three optical nudges off the scale per page are acceptable, with a comment.

**Rhythm comes from contrast between tight and generous.** The same gap everywhere gives everything equal weight, which is no hierarchy.

| Relationship | Space |
| --- | --- |
| Icon to its label; label to its field | 4 to 8px |
| Lines within one item (title and its description) | 8 to 12px |
| Items within a group | 16 to 24px |
| Heading to the content it introduces | 16 to 24px (one line under it); 40 to 64px to the section's body |
| Between unrelated groups | 48 to 72px |
| Between sections | 96 to 176px on desktop, varied; 56 to 96px on phones |

- **More space above a heading than below it**, at least twice as much, so the heading belongs to what follows.
- **Inside is tighter than outside.** Padding within a group is smaller than the gap between groups; otherwise groups dissolve.
- **Space is earned by mass.** A 144px gap frames a 700px section and is a hole under a 200px one. If a page looks empty, the fix is a bigger heading, a bigger visual or a fuller section, not a smaller gap.
- **Vary section gaps** across two or three values rather than one; a band (changed background) can take less.
- Use `gap` on the parent for sibling spacing; reserve `margin` for the exceptions.
- Card and panel padding: 24 to 40px on marketing pages, 12 to 20px in product UI. Padding is at least half the text's line height on every side, and never under 8px.

## 4. Grouping without boxes

Reach for containment in this order, and stop at the first that works:

1. **Space.** Proximity alone groups most things.
2. **Alignment.** A shared edge or baseline.
3. **A hairline.** One pixel, low contrast, between rows or above a group.
4. **A tinted band or well.** A change of ground, no border.
5. **A card.** A border or a shadow (not both), for content that is independent, of a different kind from its surroundings, or clickable as a whole.

Rules that follow:

- Never a card inside a card, or a bordered box inside a tinted well. One level of containment.
- White cards floating on a grey page is the default kit. If the page needs separation, change the ground of the whole band instead.
- Climb different rungs at different seams. A page that separates every section the same way reads as a template.
- A row of statistics is parted by vertical hairlines, not by putting each in a card.
- One radius per nesting level, and inner radius equals outer radius minus the padding between them (minimum 2px). Mismatched concentric corners are visible at a glance.
- A shadow means "this floats above the page" (menus, dialogs, a dragged item). Resting content does not need one.

## 5. The first screen

On a marketing page the first screen is the argument. It must say what this is, show the real thing, and offer the action, without scrolling, at 1280x800.

**What it shows**, in order of preference: the product working (a real capture or a faithful build), the photograph that is the place or object, the action itself (the booking times, the search, the subscribe field with the latest issue), the content itself (the menu, the lineup, the list of issues), or type at poster scale when the subject is words. A gradient with a headline on it shows nothing.

**Postures.** Pick one deliberately; text beside a picture is the commonest generated hero, so take it only when the picture is the strongest thing available.

| Posture | Shape | Use when |
| --- | --- | --- |
| Split | Text on 5 or 6 columns, visual on 6 or 7 at 60 to 75% of the screen height | The product or a photograph is the proof |
| Poster | Full-bleed photograph or colour, text on its calmest area | One image is the place |
| Type-led | Headline at display scale across 8 to 12 columns, no picture | The subject is an idea or words |
| Action-led | The form, search or picker is the visual, with a short head | The visitor arrived to do one thing |
| Content-led | The list, schedule or catalogue starts on the first screen under a small head | The content is why people come |
| Banner | A short head (50 to 60% of the screen) and the first section visible | Docs, references, utilities |

**Rules.**

- Headline of about seven words (50 characters), one sentence of support, one or two actions. Everything else waits.
- The hero is one screen and only one: the next section starts near the fold, not 300px above or below it.
- Centre the content vertically in its screen, slightly high: space below about 1.0 to 1.5 times the space above. Do not leave a dead band of more than about 160px above the fold.
- A visual in the hero is large: at least half the width and 60% of the height, or a tall object (a phone, a bottle, a book cover) at 75% of the height. Small hero images read as clip art.
- Spend spare height on a bigger visual or bigger type, never on more copy.
- Size with `min-height: 100svh` or `dvh` minus the navigation, never `100vh`, which is wrong on phones.
- At most two elements on the centre line. Label, headline, sentence and buttons all centred is the stock composition; break one alignment.

## 6. Sections

A section is one piece of the page's content shown at its best. Decide the content, then the form.

- **Six to nine sections** including the first screen and footer; five on a thin brief. Height follows content. Never pad a page toward a length.
- **Each section has mass:** a visual at least 360px tall, a set of three or four items across the width, a list or table of three or more rows, a working control, or a statement set at heading size. A heading and a paragraph are a heading block, not a section; merge it or build it out.
- **The body uses the width.** Its widest row reaches about ten of twelve columns. A narrow text column with an empty right half is the signature of a sparse generated page.
- **The head block** is a heading of about six words, at most one supporting line, left-aligned on columns 1 to 6, or split with the heading on the left and the line on the right.
- **Never more than two neighbours with the same skeleton.** Heading, grid, heading, grid reads as a template however good each grid is.
- **Pace.** Follow a dense section (grid, table, index) with a quiet one (statement, large image). Alternate grounds once or twice a page, not at every section.
- **End on the page's job.** The close is the action in its real form (the booking, the buy box, the download, the next date and the address), or simply the last strong section. An email sign-up is a close only for things that recur.
- **About 80 words per screen** on a marketing page, labels included. Nobody reads a landing page; they take one idea per screen or leave.

## 7. Compositions

Arrangements to build sections from. Use three to six different ones on a page and do not repeat one in neighbouring sections. Twelve of them are written out as CSS in `compositions.md` and built in `assets/compositions.html`.

| Composition | Shape | Notes |
| --- | --- | --- |
| Split | Text block beside a visual | Change the ratio between two splits (5 and 7, then 4 and 8); mirror once at most |
| Showcase | One visual across the full width at 16:9 to 21:9 | At most two smaller visuals under it, unequal |
| Grid | Three or four like items, or two by two | Each with its own image, figure or strong title; equal heights; never empty frames |
| Bento | Four to six tiles in mixed spans | One clearly the lead; real, different content in each |
| Rows | Three to five full-width rows parted by hairlines | Title on the left columns, detail on the right; good for FAQ, features, price lists |
| Table | Full width, a few rows, tabular numerals | The naming column one weight heavier |
| Figures | Three or four real numbers at large size, parted by vertical hairlines | Only numbers that were supplied |
| Steps | Three or four stages as a real ordered list | Only for a process the visitor actually goes through |
| Statement | One sentence across eight to ten columns at heading scale | Once per page |
| Band | A change of ground edge to edge | Holds the action or a single fact |
| Rail | A horizontal run past the container edge | Five or more items, the next one cut off to show there is more; keyboard and touch scrollable |
| Pinned | A visual held sticky while short panels scroll past | Unpins on small screens |
| Switcher | One area with two to five states behind a segmented control | Every state real; the first visible without scripts |
| Index | A dense list of the page's own items with facts in columns | Six to twenty rows |
| Schedule | Time against day or place | For times a visitor plans around |
| Offer | The thing for sale with options, price and action | Often the hero on a shop page |

Steps, figures and a closing band are the easiest reaches and appear on most generated pages. Use them when the content is a process, a set of supplied numbers, or a real action; not to fill a slot.

## 8. Density

Density should match how often the screen is used and how much the user must compare.

| Level | Where | Row height | Body size | Section gap |
| --- | --- | --- | --- | --- |
| Open | Marketing, landing pages | n/a | 16 to 18px | 96 to 176px |
| Comfortable | Docs, settings, consumer apps | 44 to 56px | 16px | 48 to 72px |
| Compact | Dashboards, admin, data tools | 32 to 40px | 13 to 14px | 24 to 32px |

- Dense is not cramped: keep alignment exact, row heights constant, and padding consistent, and a compact screen stays calm.
- Sparse is not elegant: generous space around too little content reads as unfinished.
- Do not mix levels on one screen without a reason (a compact table inside a comfortable page is a reason).

## 9. Responsive behaviour

- **Two breakpoints** cover most pages: about 60rem (960px), where multi-column layouts stack, and about 40rem (640px), where type and gutters step down. Write them in `rem`. Add a third only where the content itself breaks.
- **Fluid for sizes, discrete for structure.** `clamp()` for type and spacing that scale continuously; media or container queries for layouts that change shape.
- **Stack in reading order.** Head block, then body; a split's text before its visual unless the visual is the point; grids go to two columns, then one; a bento shows its lead tile first; a pinned pair unpins; a rail stays a rail.
- **Everything the desktop shows, the phone gets.** Hiding 40 words or a table column on small screens is a redesign decision, not a breakpoint.
- **Navigation.** Links that no longer fit go behind a menu; two or three short ones that fit may stay. The primary action stays visible.
- **Controls never wrap their labels.** Shorten the label, then `white-space: nowrap`, then collapse the row.
- **Tables.** Keep the naming column and the action column in view: restack each row as a labelled block, or make the first column sticky and let the rest scroll with a visible cue. Ten columns on a phone is a redesign.
- **Capability, not width.** `@media (hover: hover)` for hover effects, `(pointer: coarse)` for larger targets. Never rely on hover to reveal something essential.
- **Units.** `dvh` or `svh` for anything meeting the browser's chrome on phones; `width: 100%`, never `100vw`; fold `env(safe-area-inset-*)` into the gutter when the layout runs edge to edge.
- **Container queries** for components that live in different widths (a card in a sidebar and in a main column).
- **Phones get larger UI text, not smaller.** Body stays at 16px; labels and navigation may step up.
- **Languages.** Leave room for strings 30 to 40% longer; use logical properties (`margin-inline`, `padding-block`).
- Check at 320, 375 or 390, 768, 1024, 1280, 1440 and 1920.

## 10. CSS that prevents the common breakages

```css
*, *::before, *::after { box-sizing: border-box; }
html, body { overflow-x: clip; }                 /* clip keeps position: sticky working; hidden breaks it */
img, video, svg { max-width: 100%; height: auto; display: block; }
h1, h2 { overflow-wrap: break-word; min-width: 0; text-wrap: balance; }
.grid > * { min-width: 0; }                      /* grid and flex children may shrink below their content */
.btn { white-space: nowrap; }
html { scroll-padding-top: 5rem; }               /* anchor targets clear a sticky header */
.sticky-header { position: sticky; top: 0; z-index: var(--z-sticky); }
.sticky-subhead { position: sticky; top: var(--header-height); } /* never two elements at top: 0 */
```

- A dropdown or tooltip inside an `overflow: hidden` or `auto` ancestor gets clipped. Use the popover API, a `dialog`, or `position: fixed`.
- Named z-index levels only (raised, sticky, dropdown, modal, toast, tooltip). A bare `z-index: 9999` starts a war.
- Reserve space for anything that loads late (images with `width` and `height`, an `aspect-ratio` on embeds, `min-height` on helper text) so the layout does not jump.
- Prefer `aspect-ratio` and `object-fit: cover` to fixed pixel heights for media.

## 11. Checks

Scroll the page one screen at a time at 1440x900 and answer from what is rendered.

- On each screen, is something large enough to be that screen's reason?
- Squint: is there a first, a second, and visible groups?
- Do left edges line up from the navigation to the footer?
- Is there more space above each heading than below it? Are tight and generous gaps both present?
- Does any neighbouring pair of sections share a skeleton?
- Is anything boxed that space alone could group?
- At 1920, did the content stay put while the margins grew?
- At 390, is everything still there, in reading order, with no sideways scroll and no wrapped button?
- Does the longest real heading, the longest name and an empty list each still hold the layout?
