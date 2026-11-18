# Scales with real values

Read this when choosing type, spacing, radius, shadow, motion, z-index or breakpoint values. Every scale here is closed: a fixed set of steps, used by name. Start from these numbers and change them on purpose, rather than inventing a scale per project.

## Contents

1. Three densities
2. Type
3. Space
4. Radius and borders
5. Elevation
6. Motion
7. Stacking
8. Breakpoints, containers and controls

## 1. Three densities

The same token names carry different values depending on what the screen is for. Decide this first; most "the spacing feels off" problems are a marketing scale on a tool or the reverse.

| Token | Marketing page | Product UI | Reading page |
| --- | --- | --- | --- |
| `--text-md` (body) | 1rem to 1.125rem | 0.875rem (1rem in inputs on touch) | 1.0625rem to 1.1875rem |
| Headings | fluid, large jumps | fixed, small jumps | fixed, modest |
| `--leading-body` | 1.6 | 1.45 to 1.5 | 1.65 to 1.7 |
| `--space-9` (between sections) | 72px to 128px, fluid | 32px to 48px | 48px to 72px |
| `--control` | 44px to 48px | 32px to 36px with a pointer, 44px on touch | 44px |
| `--container` | 72rem | full width between fixed side panels | one column of `--measure` |
| `--card-pad` | 24px to 32px | 12px to 16px | not applicable |

`assets/tokens.css` ships the marketing values. For a tool, load this after it:

```css
/* product density */
:root {
  --text-sm: 0.8125rem;   /* 13 */
  --text-md: 0.875rem;    /* 14 */
  --text-lg: 1rem;        /* 16 */
  --text-xl: 1.25rem;     /* 20 */
  --text-2xl: 1.5rem;     /* 24 */
  --text-3xl: 1.875rem;   /* 30 */
  --leading-body: 1.5;
  --control: 2.25rem;     /* 36 */
  --card-pad: var(--space-4);
  --space-9: var(--space-7);
}
@media (pointer: coarse) {
  :root { --control: 2.75rem; }
  input, select, textarea { font-size: 1rem; }   /* under 16px, iOS zooms the page on focus */
}
```

## 2. Type

### The scale

| Token | Marketing | Product | Typical use |
| --- | --- | --- | --- |
| `--text-xs` | 0.75rem (12) | 0.75rem (12) | the floor: table meta, badges, legal |
| `--text-sm` | 0.875rem (14) | 0.8125rem (13) | labels, captions, secondary rows |
| `--text-md` | 1rem (16) | 0.875rem (14) | body |
| `--text-lg` | 1.1875rem (19) | 1rem (16) | lead paragraph; panel title in a tool |
| `--text-xl` | 1.5rem (24) | 1.25rem (20) | item title; page title in a tool |
| `--text-2xl` | 28 to 48, fluid | 1.5rem (24) | section head |
| `--text-3xl` | 36 to 76, fluid | 1.875rem (30) | display; a headline number in a tool |

Rules that keep it working:

- Seven sizes is the ceiling. If a design seems to need an eighth, two existing steps are too close or a weight change would do the job.
- Adjacent heading steps differ by at least 1.25 times, so two levels are never mistaken for one. Small text steps can sit closer (1.14 to 1.2).
- Sizes are in rem so the reader's browser setting still works. Pixels are for borders.
- Nothing meant to be read goes under 12px, and running text does not go under 14px.
- Use at most three weights: 400 for text, 500 or 600 for emphasis and labels, one heading weight in `--weight-head`. Build hierarchy from size and weight together before reaching for colour.

### Fluid steps

Only display sizes are fluid. Body text that grows with the viewport just makes long lines longer.

A fluid step is a straight line between two points, clamped at both ends. To go from `min` at a 400px viewport to `max` at 1280px:

```js
// node -e "..." or paste in a console
function fluid(minRem, maxRem, minVw = 400, maxVw = 1280) {
  const slope = (maxRem - minRem) / ((maxVw - minVw) / 16);      // rem per rem of viewport
  const base = minRem - slope * (minVw / 16);
  return `clamp(${minRem}rem, ${base.toFixed(3)}rem + ${(slope * 100).toFixed(2)}vw, ${maxRem}rem)`;
}
fluid(1.75, 3);     // clamp(1.75rem, 1.182rem + 2.27vw, 3rem)
fluid(2.25, 4.75);  // clamp(2.25rem, 1.114rem + 4.55vw, 4.75rem)
```

Always keep a rem term beside the vw term (`1.18rem + 2.27vw`, never `5vw` alone): a pure viewport unit ignores browser zoom, which fails WCAG 1.4.4.

### Line height and tracking

| Text | Size | Line height | Letter-spacing |
| --- | --- | --- | --- |
| Display | 48px and up | 1.05 to 1.15 | -0.02em to -0.035em |
| Headings | 24px to 40px | 1.15 to 1.25 | -0.01em to -0.02em |
| Lead, card text, UI | 16px to 20px | 1.35 to 1.45 | 0 |
| Body | 14px to 19px | 1.5 to 1.7 | 0 |
| Small labels | 12px to 13px | 1.3 to 1.4 | 0 to 0.01em |
| Uppercase labels | 11px to 13px | 1.2 | 0.04em to 0.08em |

- Line height is unitless, so it scales with the element's own size.
- Longer lines need more line height; a 75-character line wants 1.65, a 40-character card wants 1.4.
- Never set negative tracking under 16px, and never track lowercase body text out.
- For Vietnamese (and any script with stacked marks), `--leading-tight` stays at 1.15 or above. "Ễ" and "ỗ" on one line collide with descenders on the line above at 1.0 to 1.1, which Latin-only specimens never show. Test headings with a string such as "Những đường Ễ ỗ ặ Ự".

### Font tokens

```css
--font-display: "Bricolage Grotesque", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
--font-body: "Hanken Grotesk", system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif;
--font-mono: "IBM Plex Mono", ui-monospace, "SF Mono", "Cascadia Mono", Menlo, Consolas, monospace;
```

- The fallback is the same build as the web font (sans for sans, serif for serif), so a slow or failed download does not reflow the page into a different design.
- The first face must cover every language shipped. A face without Vietnamese falls back glyph by glyph, which puts two typefaces inside one word.
- Figures in columns use `font-variant-numeric: tabular-nums`; that is a rule on the table, not a second font.
- Choosing the faces is `ui-craft`'s job (its typography reference). This file only says how they become tokens.

## 3. Space

A 4px base with eight steps and one fluid section gap.

| Token | Value | Typical use |
| --- | --- | --- |
| `--space-1` | 0.25rem (4) | icon to label, between a title and its meta line |
| `--space-2` | 0.5rem (8) | inside controls, between related inline items |
| `--space-3` | 0.75rem (12) | control padding, table cell padding, tight stacks |
| `--space-4` | 1rem (16) | the default gap; between fields, between paragraphs |
| `--space-5` | 1.5rem (24) | card padding, between a heading and its content |
| `--space-6` | 2rem (32) | between groups inside a section |
| `--space-7` | 3rem (48) | between major blocks; section gap in a tool |
| `--space-8` | 4.5rem (72) | section gap on a compact page |
| `--space-9` | 72px to 128px, fluid | section gap on a marketing page |

How to use the steps:

- Spacing shows grouping. The gap between things that belong together is always smaller than the gap between groups: 8 inside a group, 16 to 24 between groups, 48 or more between sections. Equal gaps everywhere erase the structure.
- Skip a step to make a difference visible. 16 next to 24 reads as a mistake; 8 next to 24 reads as a decision.
- A box's padding is at least as large as the gap between its children, or the content looks like it is escaping.
- More space above a heading than below it (about 2:1), so the heading belongs to what follows.
- Use `gap` on flex and grid containers instead of margins on children; the scale then lives in one property per container.
- Two half steps are legitimate inside small controls: 2px and 6px. If they recur, add them deliberately as `--space-05: 0.125rem` and `--space-15: 0.375rem`. Do not let 5, 7, 10 or 15 in; they are 4, 8, 8 or 12, and 16.

## 4. Radius and borders

Pick one corner character for the whole system and express it as three nesting levels.

| Character | `--radius-s` (controls) | `--radius-m` (cards) | `--radius-l` (large frames) | Reads as |
| --- | --- | --- | --- | --- |
| Square | 0 | 0 to 2px | 2px to 4px | editorial, fashion, architecture, serious |
| Slight | 3px to 4px | 6px to 8px | 10px to 14px | tools, B2B, most products |
| Soft | 8px to 10px | 14px to 18px | 24px to 28px | consumer, friendly |
| Round | 12px, pills on controls | 20px | 32px | playful, family, wellness |

- Buttons and inputs share `--radius-s`, and share a height. A rounded button beside a square field is two systems.
- Nested corners: inner radius = outer radius minus the padding between them, floored at 0. A 16px card with 8px padding holds 8px images. Equal radii on parent and child make the gap look pinched at the corners.
- `--radius-full` (999px) is for things that are small and self-contained: chips, switches, avatars, a floating action. A pill radius on a large card is a blob.
- A radius larger than half the element's height turns it into a pill whether you meant it or not.
- Hairlines are 1px and use `--line`. An edge that must be found (an input) uses `--line-strong`. Emphasis is 2px, never a thicker hairline colour. A coloured stripe down one side of a card is decoration; remove it or make it a full state treatment.
- The focus ring is a 2px outline in `--focus` with a 2px offset, on every interactive element, shown on `:focus-visible`.

## 5. Elevation

Three levels cover everything. Most elements have none.

| Token | Use | Light recipe |
| --- | --- | --- |
| none | page sections, static cards (a border is enough) | |
| `--shadow-1` | a resting card that can be clicked or dragged | `0 1px 2px` at 7% |
| `--shadow-2` | menus, popovers, sticky bars, a hovered card | `0 2px 4px` at 5% plus `0 8px 20px -6px` at 14% |
| `--shadow-3` | dialogs, command palettes | `0 4px 8px` at 5% plus `0 24px 48px -12px` at 24% |

- Each level above the first is two layers: a tight one for contact and a wide one for ambient light. A single large blur looks like fog.
- Light comes from above: y offset positive, x offset zero, blur at least twice the offset, a negative spread on the wide layer so the shadow stays under the element.
- Tint the shadow with the neutral hue (`oklch(22% 0.03 <hue> / alpha)`), never pure black on a tinted page.
- One edge treatment per element: a border or a shadow. Both together reads as a default. The exception is dark mode.
- In dark mode a dark shadow on a dark ground is invisible. Elevation becomes a lighter surface plus a 1px ring: `0 0 0 1px var(--line)`, with a deep shadow under dialogs only. The token names stay; only the values change.
- A coloured glow is not elevation. If something glows, it is decoration and needs a reason.
- A well goes the other way: `--sunken` plus, at most, `inset 0 1px 2px` at 6%.

## 6. Motion

These tokens fix the vocabulary; `motion-craft` decides when and what to animate.

| Token | Value | For |
| --- | --- | --- |
| `--dur-fast` | 100ms | press feedback, a tick, a colour change |
| `--dur` | 160ms | hover, tooltip, menu, small reveal |
| `--dur-slow` | 320ms | drawer, dialog, accordion, anything that travels |
| `--ease` | `cubic-bezier(0.2, 0, 0, 1)` | arriving and responding: quick start, soft landing |
| `--ease-in` | `cubic-bezier(0.4, 0, 1, 1)` | leaving the screen |
| `--ease-in-out` | `cubic-bezier(0.65, 0, 0.35, 1)` | moving between two places that are both on screen |

- Duration follows the size of the change: the farther something travels or the larger it is, the longer it takes, up to about 400ms. Interface motion over half a second feels like waiting.
- Leaving is faster than arriving: use about two thirds of the entering duration.
- `linear` is for progress bars and pure opacity fades only. The browser default `ease` is not in the set; it starts too slowly to feel responsive.
- No bounce or elastic curve as a token. If one interaction earns a spring, it is a local decision.
- Every duration token is neutralised under `prefers-reduced-motion: reduce` in the wiring block of `assets/tokens.css`. Keep that block.

## 7. Stacking

| Token | Value | For |
| --- | --- | --- |
| `--z-raised` | 10 | a card lifted over its neighbours, a sticky table head inside a panel |
| `--z-sticky` | 100 | sticky page header, floating action |
| `--z-dropdown` | 200 | menus, selects, popovers |
| `--z-modal` | 300 | dialog and its scrim |
| `--z-toast` | 400 | notifications, above dialogs so errors are seen |
| `--z-tooltip` | 500 | tooltips, always on top |

- Component files use only these names. A bare `z-index: 9999` is how stacking wars start.
- Inside a component, `-1`, `0` and `1` are fine as local order, provided the component root has `isolation: isolate` so its children cannot escape into the page's stack.
- Prefer the native top layer where it exists (`<dialog>` with `showModal()`, the `popover` attribute): those need no z-index at all.

## 8. Breakpoints, containers and controls

Custom properties cannot be used inside a media query condition, so breakpoints are documented constants, not tokens. Use few, and name them by what changes.

| Width | What usually changes |
| --- | --- |
| 40rem (640px) | one column becomes two; stacked buttons go inline |
| 64rem (1024px) | navigation unfolds; a sidebar appears |
| 80rem (1280px) | the container stops growing |

- Write the narrow layout first and add `min-width` queries.
- For a component that lives in different-sized slots (a card in a sidebar and in a main column), use a container query (`container-type: inline-size` on the parent, `@container (min-width: 28rem)`), so it responds to its slot and not the screen.
- Prefer intrinsic layouts that need no breakpoint: `grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr))`, `flex-wrap`, `clamp()`.

| Token | Value | Notes |
| --- | --- | --- |
| `--container` | 72rem | page content; 80rem to 90rem for wide dashboards |
| `--measure` | 66ch | running text; 45ch to 75ch is the readable range |
| `--gutter` | `clamp(1rem, 4vw, 3rem)` | side padding; never under 16px |
| `--control` | 2.75rem (44px) | tappable height on touch; 36px or 32px with a pointer |
| narrow form | 28rem to 32rem | a sign-in or single-purpose form column |

Sizes worth fixing once so they stop varying:

- Icons: 16px beside 14px text, 20px beside 16px text and in buttons, 24px standing alone. One stroke weight (1.5px or 2px) across the set.
- Pointer targets: at least 24 by 24 CSS pixels with a pointer (WCAG 2.2, 2.5.8), 44 by 44 on touch. A 16px icon button gets its size from padding.
- Avatars: 24, 32, 40 and 64. Table rows: 36px compact, 44px default, 52px comfortable.
