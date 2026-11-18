# Motion recipes

Small, complete starting points. All of them assume these tokens; if the project has its own, substitute those.

```css
:root {
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
  --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);
  --ease-sheet: cubic-bezier(0.32, 0.72, 0, 1);
}
```

Contents: button press, hold to confirm, dropdown and popover, tooltip, modal, drawer, toast, accordion height, tabs indicator, list stagger, page-load sequence, scroll reveal, number ticker, skeleton, crossfade seam, scripted animation without a library, shared reduced-motion block.

In every transition recipe the rule on the state being entered sets the timing. That is how the exits below end up shorter than the entrances: the closed-state rule carries the exit duration, the open-state rule carries the enter duration.

## Contents

- Button press
- Hold to confirm
- Dropdown and popover
- Tooltip
- Modal
- Drawer or sheet
- Toast
- Accordion height
- Tabs indicator
- List stagger
- Page-load sequence
- Scroll reveal
- Number ticker
- Skeleton
- Crossfade seam
- Scripted animation without a library
- Shared reduced-motion block

## Button press

```css
.button { transition: transform 140ms var(--ease-out); }
.button:active { transform: scale(0.97); }
```

`:active` is a real press on touch, so it needs no hover gate. `scale()` takes the label and icon with it, which is what makes it read as physical. For full-width rows change `background-color` instead.

## Hold to confirm

For a destructive action where one click is too easy. The fill is progress, so it is linear; the release is the system answering, so it is fast.

```html
<button class="hold">Delete project<span class="hold-fill" aria-hidden="true">Delete project</span></button>
```

```css
.hold { position: relative; }
.hold-fill {
  position: absolute; inset: 0; display: grid; place-items: center;
  background: var(--danger, #c0362c); color: #fff; border-radius: inherit;
  clip-path: inset(0 100% 0 0);
  transition: clip-path 200ms var(--ease-out);
}
.hold:active .hold-fill { clip-path: inset(0 0 0 0); transition: clip-path 2s linear; }
```

Fire the action from a `pointerdown` timer of the same 2s, cancelled on `pointerup` and `pointerleave`, and give keyboard users an ordinary confirm step.

## Dropdown and popover

Native popover, no script for the animation. It grows from the corner nearest its trigger.

```html
<button popovertarget="menu">Options</button>
<div id="menu" popover class="menu">...</div>
```

```css
.menu {
  transform-origin: top left;              /* the corner that touches the trigger */
  opacity: 0; transform: scale(0.96);
  transition: opacity 120ms var(--ease-out), transform 120ms var(--ease-out),
              overlay 120ms allow-discrete, display 120ms allow-discrete;
}
.menu:popover-open {
  opacity: 1; transform: scale(1);
  transition-duration: 180ms;
}
@starting-style {
  .menu:popover-open { opacity: 0; transform: scale(0.96); }
}
```

With a headless library, put the same two states on its open and closed data attributes and use the transform-origin variable it provides. Do not stagger the items. If the menu opens from a keyboard shortcut, set both durations to 0.

## Tooltip

```css
.tooltip {
  transform-origin: var(--tooltip-origin, bottom center);
  opacity: 0; transform: scale(0.97);
  transition: opacity 125ms var(--ease-out), transform 125ms var(--ease-out);
}
.tooltip[data-open] { opacity: 1; transform: scale(1); }
.tooltip[data-instant] { transition-duration: 0ms; }
```

Delay the first one 500 to 800ms on hover and 0ms on focus. While any tooltip in the group is open, set `data-instant` on the others so moving along a toolbar is immediate. It must stay open while the pointer is over it and close on Escape.

## Modal

Native `<dialog>` opened with `showModal()`: focus trap, Escape and backdrop come free.

```css
dialog {
  opacity: 0; transform: scale(0.96);
  transition: opacity 150ms var(--ease-out), transform 150ms var(--ease-out),
              overlay 150ms allow-discrete, display 150ms allow-discrete;
}
dialog[open] { opacity: 1; transform: scale(1); transition-duration: 250ms; }
@starting-style { dialog[open] { opacity: 0; transform: scale(0.96); } }

dialog::backdrop {
  background-color: rgb(0 0 0 / 0);
  transition: background-color 150ms ease, overlay 150ms allow-discrete, display 150ms allow-discrete;
}
dialog[open]::backdrop { background-color: rgb(0 0 0 / 0.45); transition-duration: 250ms; }
@starting-style { dialog[open]::backdrop { background-color: rgb(0 0 0 / 0); } }
```

`transform-origin` stays `center`: a modal is not anchored to its trigger. Animate backdrop and panel together so they read as one surface. In browsers without `@starting-style` or `allow-discrete` the dialog simply appears, which is an acceptable fallback.

## Drawer or sheet

```css
.drawer {
  transform: translateY(100%);
  transition: transform 300ms var(--ease-sheet);
}
.drawer[data-open] { transform: translateY(0); transition-duration: 500ms; }
```

The sheet curve is very steep at the start, which is why 500ms still feels quick. A small floating panel that does not touch the screen edge should use about 200ms instead. As soon as it can be dragged, the release must be handled as a gesture; see the drag example in `scroll-gestures-transitions.md`.

## Toast

Transitions, not keyframes, because a second toast can arrive while the first is still moving.

```css
.toast {
  opacity: 1; transform: translateY(0);
  transition: opacity 400ms ease, transform 400ms ease;
}
@starting-style { .toast { opacity: 0; transform: translateY(100%); } }
.toast[data-leaving] { opacity: 0; transform: translateY(100%); transition-duration: 250ms; }
```

Dwell 4 to 6 seconds, pause the timer on hover and focus, and let error toasts with an action stay until dismissed. A toast that came from the bottom is swiped down to dismiss. Do not toast a success the user can already see on the page.

## Accordion height

Animating to `height: auto` does not work, and measuring in script is fragile. Animate a grid track instead.

```html
<div class="collapse" data-open>
  <div class="collapse-inner">Content of any height</div>
</div>
```

```css
.collapse {
  display: grid; grid-template-rows: 0fr;
  transition: grid-template-rows 220ms var(--ease-out);
}
.collapse[data-open] { grid-template-rows: 1fr; }
.collapse-inner { overflow: hidden; min-height: 0; }
.collapse:not([data-open]) .collapse-inner { visibility: hidden; transition: visibility 0s 220ms; }
```

This is one of the few sanctioned layout animations: it runs layout every frame, so keep it at or under 250ms and do not nest several. The `visibility` line removes collapsed content from the tab order after the close finishes. Set `aria-expanded` on the trigger.

## Tabs indicator

One indicator element moves by transform; nothing changes width.

```html
<div class="tabs" role="tablist">
  <button role="tab" aria-selected="true">Overview</button>
  <button role="tab" aria-selected="false">Activity</button>
  <span class="tabs-indicator" aria-hidden="true"></span>
</div>
```

```css
.tabs { position: relative; display: flex; }
.tabs-indicator {
  position: absolute; left: 0; bottom: 0; height: 2px; width: 100px;
  background: currentColor; transform-origin: left;
  transition: transform 240ms var(--ease-in-out);
}
```

```js
function moveIndicator(tablist, tab, animate = true) {
  const bar = tablist.querySelector(".tabs-indicator");
  if (!animate) bar.style.transitionDuration = "0ms";
  bar.style.transform = `translateX(${tab.offsetLeft}px) scaleX(${tab.offsetWidth / 100})`;
  if (!animate) requestAnimationFrame(() => (bar.style.transitionDuration = ""));
}
```

Call it without animation on first paint, after fonts load and on resize, and with animation on selection. `--ease-in-out` is right here because the bar is travelling, not entering. `scaleX` is fine for a flat underline; for a rounded pill it distorts the corners, so either animate `width` on an absolutely positioned childless pill, or duplicate the tab list in its active colours and animate a `clip-path: inset()` window over the active tab, which also keeps text and background colour perfectly in sync. If the indicator moves during a route change, keep it in CSS so it survives the busy main thread.

## List stagger

For a group seen occasionally. Not for menus, tables, or lists loaded many times a day.

```css
@media (prefers-reduced-motion: no-preference) {
  .stagger > * { animation: rise 320ms var(--ease-out) both; }
  .stagger > :nth-child(2) { animation-delay: 50ms; }
  .stagger > :nth-child(3) { animation-delay: 95ms; }
  .stagger > :nth-child(4) { animation-delay: 130ms; }
  .stagger > :nth-child(n + 5) { animation-delay: 160ms; }
}
@keyframes rise { from { opacity: 0; transform: translateY(8px); } }
```

The gaps shrink (50, 45, 35, 30) and everything from the fifth item on arrives together, so item 20 never waits. `both` holds the first frame during the delay so delayed items do not flash. The keyframe only has a `from`, so with animations off the content is simply there. Items are interactive during the animation.

## Page-load sequence

One authored entrance for a hero: lead, then support, decoration fades only. Pure CSS, so it does not depend on script and does not hide content when script fails.

```css
@media (prefers-reduced-motion: no-preference) {
  .hero-title   { animation: enter 600ms var(--ease-out) both; --rise: 14px; }
  .hero-lede    { animation: enter 520ms var(--ease-out) 80ms both; --rise: 10px; }
  .hero-actions { animation: enter 520ms var(--ease-out) 140ms both; --rise: 6px; }
  .hero-badge   { animation: enter 400ms ease both; --rise: 0px; }
}
@keyframes enter { from { opacity: 0; transform: translateY(var(--rise, 10px)); } }
```

Keep the whole thing near one second, never repeat it on scroll, and never put a loader or gate in front of it. Do not fade the largest image or the headline in from zero if it is the page's largest contentful paint; let the picture settle by scale (1.04 to 1) instead of opacity.

## Scroll reveal

Marketing surfaces only, structural blocks only, once per element, small travel. Content is visible unless script is running.

```html
<script>document.documentElement.classList.add("js");</script>
```

```css
@media (prefers-reduced-motion: no-preference) {
  .js [data-reveal] {
    opacity: 0; transform: translateY(12px);
    transition: opacity 500ms var(--ease-out), transform 500ms var(--ease-out);
  }
  .js [data-reveal].is-seen { opacity: 1; transform: none; }
}
```

```js
const io = new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    entry.target.classList.add("is-seen");
    io.unobserve(entry.target);
  }
}, { rootMargin: "0px 0px -15% 0px" });
document.querySelectorAll("[data-reveal]").forEach((el) => io.observe(el));
```

Never apply it to the first screen, to body paragraphs, or to every section in a row: the same fade-up at each seam is the most recognisable template tell. Three or four reveals on a page is plenty. For motion that follows the scrollbar rather than firing once, see the scroll timeline section in `scroll-gestures-transitions.md`.

## Number ticker

The real figure is in the HTML. Script only animates towards it, and only when it makes sense.

```html
<span class="ticker" data-value="12840">12,840</span>
```

```css
.ticker { font-variant-numeric: tabular-nums; }
```

```js
function tick(el, { from = 0, duration = 700, locale } = {}) {
  const to = Number(el.dataset.value);
  const fmt = new Intl.NumberFormat(locale);
  if (!Number.isFinite(to) || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    if (Number.isFinite(to)) el.textContent = fmt.format(to);
    return;
  }
  const start = performance.now();
  const easeOut = (t) => 1 - Math.pow(1 - t, 3);
  function frame(now) {
    const t = Math.min((now - start) / duration, 1);
    el.textContent = fmt.format(Math.round(from + (to - from) * easeOut(t)));
    if (t < 1) requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}
```

Use 400 to 800ms. When a value updates, count from the previous value, not from zero. Tabular numerals stop the width from jittering. Wrap the number in an element with `aria-live="polite"` only if the change must be announced, and announce the final value, not each frame. Do not count up years, prices, phone numbers or invented statistics, and do not re-run it on every refresh.

## Skeleton

```css
.skeleton {
  position: relative; overflow: hidden;
  background: var(--skeleton, rgb(0 0 0 / 0.08)); border-radius: 6px;
  opacity: 0; animation: skeleton-in 200ms ease 300ms forwards;
}
.skeleton::after {
  content: ""; position: absolute; inset: 0;
  background: linear-gradient(90deg, transparent, rgb(255 255 255 / 0.5), transparent);
  transform: translateX(-100%);
  animation: skeleton-sweep 1.4s linear 300ms infinite;
}
@keyframes skeleton-in { to { opacity: 1; } }
@keyframes skeleton-sweep { to { transform: translateX(100%); } }
@media (prefers-reduced-motion: reduce) { .skeleton::after { animation: none; } }
```

The sweep is a transform on a pseudo-element, not an animated `background-position`, so it stays on the compositor. The 300ms delay means fast responses never show a skeleton at all. Match the skeleton's boxes to the final layout's dimensions or the swap causes a layout shift. Use a skeleton where the shape of the content is known; a spinner belongs inside a button, replacing nothing but its icon.

## Crossfade seam

When two states visibly overlap during a swap and tuning timing does not fix it, soften the seam so the eye reads one object changing.

```css
.swap { transition: filter 200ms ease, opacity 200ms ease; }
.swap[data-changing] { filter: blur(2px); opacity: 0.7; }
```

## Scripted animation without a library

```js
const anim = el.animate(
  [{ clipPath: "inset(0 0 100% 0)" }, { clipPath: "inset(0 0 0 0)" }],
  { duration: 600, easing: "cubic-bezier(0.77, 0, 0.175, 1)", fill: "both" }
);
anim.finished.then(() => { anim.commitStyles(); anim.cancel(); });
```

WAAPI gives pause, reverse, `playbackRate` and a `finished` promise at CSS performance. Commit and cancel at the end so the fill does not keep overriding later style changes.

## Shared reduced-motion block

Add once, then handle anything that needs a specific alternative next to its recipe. Restricting `transition-property` keeps the fade and lets the transform change apply instantly, so nothing travels but the state change is still visible. Do not set `transform: none` here: several recipes use the transform to keep the closed state off screen.

```css
@media (prefers-reduced-motion: reduce) {
  .menu, dialog, .tooltip, .toast { transition-property: opacity, overlay, display; }
  .drawer, .collapse, .tabs-indicator, .button { transition: none; }
  .js [data-reveal] { opacity: 1; transform: none; }
}
```
