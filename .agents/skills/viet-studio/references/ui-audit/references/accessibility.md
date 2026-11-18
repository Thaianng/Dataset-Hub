# Accessibility checklist (WCAG 2.2 AA)

Contents

1. How to run it
2. Contrast and colour
3. Keyboard
4. Focus
5. Semantics and structure
6. Names, labels and images
7. Forms and errors
8. Target size and pointer input
9. Zoom, reflow and text spacing
10. Motion, flashing and timing
11. Dynamic content
12. Widget keyboard contracts
13. Common failures and their fixes
14. Severity guide

## 1. How to run it

Do the manual checks; tools only confirm. In order of yield:

1. Keyboard walk of the primary task (section 3).
2. Contrast computed for the real pairs (`scripts/contrast.mjs`).
3. Read the accessibility tree or markup for names, roles and heading order.
4. 200 percent zoom and a 320px viewport.
5. Reduced motion on.
6. A screen-reader pass of the primary task if one is available (VoiceOver, NVDA, Orca, TalkBack).
7. An automated checker (axe, Lighthouse, pa11y) if the project already has one. It finds roughly a third of issues and no ordering, naming-quality or focus-management problems.

Record for each failure: the success criterion, where, what the user experiences, the fix.

## 2. Contrast and colour

| What | Minimum | Criterion |
| --- | --- | --- |
| Text under 24px (or under 18.66px bold) | 4.5:1 | 1.4.3 |
| Large text: 24px and up, or 18.66px bold and up | 3:1 | 1.4.3 |
| Icons that carry meaning, input borders, control boundaries, chart marks | 3:1 against adjacent colour | 1.4.11 |
| Focus indicator | 3:1 against what it sits on | 1.4.11 |
| Enhanced (AAA), for long-form reading | 7:1 text, 4.5:1 large | 1.4.6 |

- Do not round up: 4.47 fails 4.5.
- Check the pairs people forget: placeholder text, muted captions, disabled-looking but active controls, link colour in running text, text on coloured buttons and badges, white text on a photograph, error text on a tinted background, text in dark mode on raised surfaces.
- Text over an image or gradient is measured at its worst point; add a scrim or a solid surface.
- Translucent colours are measured after compositing on what is behind them.
- Disabled controls are exempt from contrast, which is a reason to use them rarely, not a licence for pale active text.
- Colour is never the only signal (1.4.1): error fields get an icon and message, status gets a word, links in text get an underline or 3:1 against surrounding text plus a non-colour hover cue, charts get labels or patterns.
- Check in both themes and with `forced-colors: active` if the audience includes Windows high-contrast users: borders and focus must not vanish (use real borders or `outline`, not only `box-shadow`).

## 3. Keyboard

Walk it with the mouse unplugged.

- [ ] Every interactive element is reachable with Tab and operable with Enter or Space (2.1.1).
- [ ] Tab order follows the visual and reading order (2.4.3). No positive `tabindex`.
- [ ] Nothing traps focus except an open modal, and Escape leaves that (2.1.2).
- [ ] A skip link is the first focusable element and becomes visible on focus (2.4.1).
- [ ] Opening a dialog moves focus into it; closing returns focus to the trigger.
- [ ] The page behind a modal is inert: Tab cannot reach it.
- [ ] Menus, tabs, comboboxes and other composite widgets follow their contracts (section 12).
- [ ] Anything available on hover is available on focus (tooltips, row actions, previews).
- [ ] Drag operations have a non-drag alternative: buttons or a menu to move, reorder or resize (2.5.7).
- [ ] Single-key shortcuts can be turned off or remapped, or only fire when the relevant component has focus (2.1.4).
- [ ] Enter does not submit while an input method is composing text (Vietnamese Telex and VNI, Japanese, Chinese, Korean): check `event.isComposing` before acting on Enter in chat and search inputs.

## 4. Focus

- [ ] Focus is always visible (2.4.7). `outline: none` only with a `:focus-visible` replacement.
- [ ] The indicator is at least a 2px outline with 3:1 contrast, appears instantly, and is not clipped by `overflow: hidden` on an ancestor.
- [ ] The focused element is not hidden under sticky headers, footers or cookie bars (2.4.11). Add `scroll-padding-top` equal to the sticky header height.
- [ ] Focus is not moved unexpectedly on input or on focus (3.2.1, 3.2.2).
- [ ] After a route change in a single-page app, focus moves to the new page's heading or main region and the title updates.
- [ ] After deleting an item, focus goes to a sensible neighbour, not to the top of the document.

```css
:focus-visible { outline: 2px solid var(--focus, currentColor); outline-offset: 2px; }
html { scroll-padding-top: var(--header-height, 4rem); }
```

## 5. Semantics and structure

- [ ] `<html lang>` is set, and passages in another language carry their own `lang` (3.1.1, 3.1.2).
- [ ] A descriptive, unique `<title>` per page (2.4.2).
- [ ] One `<h1>`; headings describe their sections and do not skip levels to get a size (1.3.1).
- [ ] Landmarks: `header`, `nav`, `main`, `footer`; several `nav` elements are distinguished with `aria-label`.
- [ ] Actions are `<button>`, navigation is `<a href>`. No `div` or `span` with a click handler.
- [ ] Lists are lists, tables are tables with `<th scope>` and a caption or label; layout is not done with tables.
- [ ] Reading order in the DOM matches the visual order; CSS `order` and absolute positioning have not scrambled it (1.3.2).
- [ ] Native elements before ARIA. An ARIA role without its keyboard behaviour is worse than no role.
- [ ] No `aria-hidden="true"` on anything focusable or containing focusable content.
- [ ] `dir` is set for right-to-left content; user-supplied text of unknown direction uses `dir="auto"`.

## 6. Names, labels and images

- [ ] Every control has an accessible name that matches or contains its visible label (4.1.2, 2.5.3).
- [ ] Icon-only buttons have `aria-label` (or visually hidden text), and the icon is `aria-hidden`.
- [ ] Link text makes sense out of context: no "click here", "read more" repeated ten times, or bare URLs.
- [ ] Informative images have `alt` that conveys the same information; decorative ones have `alt=""`; complex charts have a text summary or data table nearby (1.1.1).
- [ ] Decorative SVG and canvas are `aria-hidden="true"`; meaningful SVG has `role="img"` and a label.
- [ ] Emoji used as meaning have a text equivalent; emoji are not used as icons.
- [ ] Video has captions; audio has a transcript; nothing autoplays with sound (1.2.x, 1.4.2).

## 7. Forms and errors

- [ ] Every input has a visible, persistent label tied with `for` and `id` or by wrapping. A placeholder is not a label (3.3.2).
- [ ] Required fields are marked in text or with an explained symbol, plus `required` or `aria-required`.
- [ ] Format and constraints are stated before submission, not discovered through errors.
- [ ] `autocomplete` tokens on personal fields (`name`, `email`, `tel`, `street-address`, `current-password`, `one-time-code`), with the right `type` and `inputmode` (1.3.5).
- [ ] Errors are text next to the field, tied with `aria-describedby`, with `aria-invalid="true"`; they say what is wrong and how to fix it (3.3.1, 3.3.3).
- [ ] On a failed submit, focus moves to an error summary or the first invalid field, and the user's input is preserved.
- [ ] Validation runs on blur after the field was touched, then on input; never on the first keystroke.
- [ ] Legal, financial or destructive submissions can be reviewed, confirmed or undone (3.3.4).
- [ ] Information already entered in the same process is not asked for again (3.3.7).
- [ ] Authentication allows paste and password managers and does not depend on a memory or puzzle test alone (3.3.8).
- [ ] Related controls are grouped with `fieldset` and `legend` (radio groups, address blocks).
- [ ] Submit is disabled only while a request is in flight, not as the only signal that the form is incomplete.

```html
<label for="email">Email</label>
<input id="email" type="email" autocomplete="email" aria-describedby="email-err" aria-invalid="true">
<p id="email-err">Enter an address like name@example.com.</p>
```

## 8. Target size and pointer input

- [ ] Targets are at least 24 by 24 CSS px, or have enough spacing that a 24px circle centred on each does not overlap a neighbour (2.5.8). Inline links in text are exempt.
- [ ] On touch surfaces aim for 44 by 44 (48 on Android), with 8px between adjacent targets.
- [ ] Small visuals get a larger hit area without changing layout:

```css
.icon-button { position: relative; }
.icon-button::before { content: ""; position: absolute; inset: -10px; }
```

- [ ] Actions fire on release, not on press, so they can be cancelled by moving away (2.5.2). Visual feedback still starts on press.
- [ ] Multi-point or path gestures (pinch, swipe) have a single-tap alternative (2.5.1).
- [ ] Nothing depends on hover alone; content that appears on hover can be dismissed with Escape, stays while the pointer is over it, and persists until dismissed (1.4.13).
- [ ] Zoom is not disabled (`user-scalable=no`, `maximum-scale=1`).

## 9. Zoom, reflow and text spacing

- [ ] At 200 percent browser zoom all content and functions remain, with no clipping or overlap (1.4.4).
- [ ] At 320 CSS px wide (equivalent to 400 percent zoom at 1280) content reflows into one column with no horizontal scrolling, except data tables, maps and code (1.4.10).
- [ ] With line-height 1.5, paragraph spacing 2em, letter-spacing 0.12em and word-spacing 0.16em applied by the user, nothing is cut off (1.4.12). Fixed heights on text containers are the usual cause.
- [ ] Font sizes use `rem` or `em` so the browser's default-size setting is respected; line-height is unitless.
- [ ] Orientation is not locked (1.3.4).
- [ ] Sticky bars do not swallow the viewport at high zoom; let them unstick below a height threshold.

## 10. Motion, flashing and timing

- [ ] `prefers-reduced-motion: reduce` removes travel, parallax, scale and autoplay while keeping state changes legible. A global "set every duration to 0.01ms" rule that deletes all feedback is a finding, not a fix.
- [ ] Nothing flashes more than three times a second (2.3.1).
- [ ] Anything that moves, blinks or scrolls on its own for more than 5 seconds can be paused, stopped or hidden (2.2.2): carousels, marquees, background video, animated illustrations.
- [ ] Auto-advancing content pauses on hover and on focus.
- [ ] Time limits can be extended or turned off; toasts carrying an action do not disappear on their own (2.2.1).
- [ ] No scroll-jacking; scroll-linked effects show their final readable state under reduced motion.

Motion design itself belongs to `motion-craft`; here, verify the fallback exists and works.

## 11. Dynamic content

- [ ] Status changes are announced without moving focus (4.1.3).

| Mechanism | Behaviour | Use for |
| --- | --- | --- |
| `role="status"` or `aria-live="polite"` | Announced at the next pause | Saved, results count, cart updated |
| `role="alert"` or `aria-live="assertive"` | Interrupts | Errors that block, session expiry |
| `aria-busy="true"` on a region | Holds announcements until done | A list being reloaded |

- [ ] The live region exists in the DOM before its text changes; injecting the region and the text together is often not announced.
- [ ] Announce the settled result, not every keystroke or animation frame (debounce search counts).
- [ ] Expanding controls expose `aria-expanded` and `aria-controls`; toggles expose `aria-pressed`; the current page in navigation has `aria-current="page"`.
- [ ] Loading skeletons are hidden from assistive technology or labelled as loading; spinners have a text equivalent.
- [ ] Infinite scroll has a reachable footer or a "load more" button and does not trap keyboard users.

## 12. Widget keyboard contracts

Prefer the native element or a maintained headless component. If a custom one exists, it must do this.

| Widget | Keys |
| --- | --- |
| Button | Enter and Space activate |
| Link | Enter activates |
| Dialog | Focus moves in on open; Tab cycles inside; Escape closes; focus returns to the trigger. Use `<dialog>` with `showModal()` |
| Menu button | Enter, Space or Down opens and focuses the first item; arrows move; Escape closes and refocuses the button; Tab closes |
| Tabs | One Tab stop; arrow keys move between tabs; Home and End jump; the panel is the next Tab stop |
| Accordion | Each header is a button with `aria-expanded`; Enter and Space toggle |
| Combobox, autocomplete | Typing filters; Down opens the list; arrows move a visual highlight while focus stays in the input (`aria-activedescendant`); Enter selects; Escape closes |
| Listbox, select | Arrows move; typing jumps to a match; Enter or Space selects |
| Switch | A checkbox with `role="switch"`; Space toggles; the label names the setting, not its state |
| Slider | Arrows step; Home and End go to the limits; value exposed with `aria-valuenow` or a native range input |
| Tooltip | Appears on focus as well as hover; Escape dismisses; never the only place for essential information |
| Toast | Announced through a status region; does not steal focus; reachable if it carries an action |
| Data grid | Tab enters and leaves; arrows move between cells only if it truly is a grid, otherwise keep it a plain table |

## 13. Common failures and their fixes

| Failure | Fix |
| --- | --- |
| `<div onclick>` | `<button type="button">`; style it to look the same |
| `outline: none` globally | Remove; style `:focus-visible` instead |
| Placeholder as the only label | Add a visible `<label>` |
| Icon button with no name | `aria-label`, icon `aria-hidden="true"` |
| Grey text at 3:1 | Darken to the nearest passing token (`contrast.mjs --suggest`) |
| Modal that lets Tab escape to the page | `<dialog>` with `showModal()`, or `inert` on the rest |
| Error shown only by a red border | Add text and an icon, `aria-invalid`, `aria-describedby` |
| Custom select with no keyboard support | Native `<select>`, or a maintained listbox component |
| Heading levels chosen for size | Correct the levels; set size with a class |
| `tabindex="5"` | Remove; reorder the DOM |
| Focus ring clipped by `overflow: hidden` | `overflow: clip` with `overflow-clip-margin`, or move the ring inside with a negative `outline-offset` |
| Carousel that never stops | Pause control, pause on hover and focus, off under reduced motion |
| `user-scalable=no` | Remove; set inputs to 16px to stop iOS focus zoom |
| Image of text | Real text |
| `aria-label` on a non-interactive `div` | Remove, or give the element a role that takes a name |
| Hidden content still focusable | `hidden`, `inert` or `visibility: hidden`, not only `opacity: 0` or off-screen positioning |

## 14. Severity guide

| Severity | Accessibility examples |
| --- | --- |
| P0 | Primary action unreachable by keyboard; focus trap with no exit; form cannot be submitted with a screen reader; content flashes |
| P1 | Any other AA failure on the main path: body text contrast, no visible focus, unlabeled inputs, missing error text, zoom breaks layout, no reduced-motion path for large motion |
| P2 | AA failures off the main path; vague link text; heading order; missing `autocomplete`; target between 24 and 44px on touch |
| P3 | AAA-level improvements; redundant ARIA; alt text that could be better |
