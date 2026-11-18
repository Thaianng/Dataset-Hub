# Motion craft

In a product people use all day, good motion is mostly invisible: it tells the user the interface heard them, shows where something came from, and is over before they wait for it. The usual failure is the opposite. Every element fades up on scroll, every card lifts on hover, a dropdown takes 400ms with `ease-in`, and each piece is smooth on its own while the product feels slow. The second failure is the right motion built from the wrong parts: `transition: all`, `scale(0)`, keyframes on something the user can re-trigger, a layout property animated on a busy page.

There is a third failure, and it is the opposite of the first: a landing page, portfolio or launch page that only fades its buttons. A visitor sees that page once, the motion is part of what is being shown, and a still page there reads as unfinished. So settle the surface before anything else. On a tool, dashboard, form or document, motion is quiet and the gates below can end with none. On a showpiece surface (marketing or launch page, portfolio, event page, deck cover, or any request for something "ấn tượng", "wow", "hoành tráng", "stunning") the page gets a choreographed entrance, one scroll-driven signature moment and pointer response, built from `references/showpiece.md`, with a complete still page underneath for reduced motion.

Make the decisions below in order. The first two can end with no animation at all, and that is a valid result. State the decision in one line and write the code; do not offer a menu of options.

## Reference files

- `references/recipes.md`: working CSS and JS for dropdown, tooltip, modal, toast, accordion, tabs indicator, button press, hold to confirm, list stagger, page-load sequence, scroll reveal, number ticker, skeleton. Read it before building any of these; start from the recipe.
- `references/scroll-gestures-transitions.md`: CSS scroll timelines, pinned sequences, scrubbed video, drag and swipe physics with a complete vanilla example, and the View Transitions API. Read it when the motion is tied to scroll position, a pointer drag, or a navigation between views.
- `references/showpiece.md`: the motion budget for pages meant to be remembered, how to choose the signature moment, the one-variable scroll model, and run-tested recipes (masked headline entrance, pinned scene, words that fill in, counted figures, stacking cards, marquee, tilt, magnetic button). Read it for any marketing, launch, portfolio or event page, and whenever the user says the result lacks effects or impact.
- `references/mobile.md`: React Native with Reanimated and Gesture Handler, haptics, and the rules that make a mobile web page feel native. Read it for any app or touch-first surface.
- `references/vocabulary.md`: named motion patterns with a one-line meaning. Read it when the user describes an effect without naming it, or when you need the precise term to put in a plan.

## The decisions, in order

### 1. Should it animate at all

Frequency of use decides first.

| How often the user sees it | Decision |
| --- | --- |
| 100+ times a day: keyboard shortcuts, command palette, tab switches, typing, list navigation | No animation |
| Tens of times a day: hover, row selection, frequent toggles | Near-imperceptible (colour or opacity, 150ms or less) or nothing |
| Occasionally: modals, drawers, toasts, menus | Standard animation |
| Rarely or once: onboarding, success, empty states | The place longer or playful motion belongs |
| Once per visitor, and the page exists to impress: marketing or launch page, portfolio, deck cover | Motion is expected. Spend the showpiece budget in `references/showpiece.md` |

Anything triggered from the keyboard is in the first row regardless of how it looks, because the hand is already moving to the next key.

Then name the purpose in one word: feedback, spatial continuity (where it came from or went), state change, softening a jarring swap, explanation, or delight (rare tier only). If you cannot name it, do not build it. Data the user is reading or acting on (tables, charts, figures) does not move for style; a number may tick only when its value really changed.

Removal test for existing motion: if it were instant, what would be lost? If nothing, cut it.

### 2. Which tool

Take the first row that fits. Do not add a library for a fade.

| Need | Tool |
| --- | --- |
| Hover, press, a state flipped by a class or attribute | CSS transition |
| Entry when an element is inserted or shown | CSS transition with `@starting-style` |
| Predetermined motion, loops, anything that plays while the page is loading | CSS animation |
| Scripted control without a dependency | Web Animations API (`el.animate()`) |
| Springs, layout animation, exit of unmounted nodes, gesture values | The project's existing motion library, else Motion |

CSS and WAAPI animations of `transform` and `opacity` can run off the main thread, so they stay smooth during hydration and data loading. A `requestAnimationFrame` loop cannot.

If the request is really for a component (drawer, toast stack, command menu, select), use the project's headless primitives or an established library and animate that. Hand-rolled versions lose focus management and Escape handling.

### 3. Which property

- Animate `transform` and `opacity`. They skip layout and paint.
- `clip-path` is the useful third: reveals, wipes, hold-to-confirm fills, synced tab colour changes.
- Never `transition: all`. It animates whatever changes next, including layout properties nobody meant. List the properties.
- Do not animate `width`, `height`, `top`, `left`, `margin`, `padding` or `border-width`. Use `scale()` to grow, `translate()` to move. For a collapsing panel use the grid-rows technique in the recipes and keep it short, because it does cost layout on every frame.
- A shadow that changes on hover repaints every frame. Fade the opacity of a pseudo-element that already has the larger shadow instead.
- Never start from `scale(0)`. Enter from `scale(0.95)` to `scale(0.97)` with `opacity: 0`; nothing real appears from a point.
- Percentages in `translate()` refer to the element's own size, so `translateY(100%)` hides a sheet of any height.
- Keep animated `blur()` under 20px; 2 to 5px is enough to soften a crossfade, and Safari pays heavily above that.

### 4. How long

| Element | Duration |
| --- | --- |
| Press feedback | 100 to 160ms |
| Hover colour or opacity | 120 to 150ms |
| Tooltip, small popover | 125 to 200ms |
| Dropdown, select, menu | 150 to 250ms |
| Tabs indicator, toggle, accordion | 200 to 250ms |
| Modal | 200 to 300ms |
| Drawer or sheet attached to a screen edge | 300 to 500ms with the sheet curve |
| Toast | about 400ms |
| Stagger step | 30 to 80ms, whole group under about 300ms in product UI |
| Marketing hero entrance, one authored moment | 500 to 800ms per element, about 1.1s in total |

Product UI stays under 300ms; modals, sheets and toasts are the stated exceptions. Scale duration with distance travelled: a 4px nudge and a full-screen slide should not share a number. A spinner or skeleton for work that finishes in under 300ms reads as a glitch, so delay its appearance.

### 5. Which easing, or a spring

```css
:root {
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);      /* entering, exiting, responding to the user */
  --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);  /* something already on screen travelling from A to B */
  --ease-sheet: cubic-bezier(0.32, 0.72, 0, 1);    /* edge-attached drawers and sheets, iOS-like */
}
```

| Situation | Easing |
| --- | --- |
| Appearing, disappearing, responding to input | `--ease-out` |
| Moving or morphing while staying on screen | `--ease-in-out` |
| Hover colour change | `ease` |
| Progress, marquee, hold-to-confirm fill, scroll-scrubbed motion | `linear` |

- If the project already defines easing or duration tokens, use them and extend them. A second motion scale beside the first is a defect (token design belongs to `design-tokens`).
- The CSS keywords (`ease-out`, `ease-in-out`) are too gentle to read as intentional; use the curves above.
- Do not use `ease-in` on interface elements. It starts slowly, which delays the exact frame the user is watching for, so the same duration feels slower. Some guides ease exits in; this kit eases them out and makes them shorter instead, because a dismissal should respond at once.
- No bounce or overshoot on state changes. Overshoot belongs only where the user applied force.

Use a spring when a pointer was involved (drag release, swipe, anything the user can catch and reverse), because a spring retargets from its current velocity while a timed curve restarts.

```js
{ type: "spring", duration: 0.4, bounce: 0 }    // default settle, no overshoot
{ type: "spring", duration: 0.5, bounce: 0.2 }  // after a flick or throw; keep bounce within 0.1 to 0.3
```

A spring that feels strange usually needs more damping (less bounce). Smaller elements need a little more bounce than large ones to read the same.

### 6. Origin and direction

- A popover, menu or tooltip scales from its trigger: set `transform-origin` to the edge or corner nearest the trigger (headless libraries expose it as a custom property). A centred modal is the exception and keeps `center`.
- Leave the way you came. A panel that slid in from the right exits right; a toast that rose from the bottom is swiped down. This is what makes the dismiss gesture guessable.
- Forward navigation brings content in from the right, back from the left. Tabs are peers, not a hierarchy, so they crossfade or do not animate.

### 7. Enter versus exit, and interruption

- Exits are shorter and simpler than entrances, about 60 to 75 percent of the enter duration, and everything leaves together. Never reverse-stagger a closing group.
- Be slow where the user is deciding and fast where the system answers: a hold-to-confirm fill takes 2s linear, its release snaps back in 200ms.
- Use transitions, not keyframes, for anything that can be triggered again mid-flight (toasts, toggles, hover, menus). A transition retargets from the current value; a keyframe animation restarts from its first frame and jumps.
- Never block input while something animates. Everything visible is clickable immediately.
- When an item is removed, take it out of the flow at once (`position: absolute` at its current box, or the library's pop-layout mode) so siblings close the gap while it fades. Waiting for the exit to finish before the gap closes is what makes lists feel slow.
- Test by re-triggering halfway: hover out mid-enter, click Next twice, open a second toast during the first.

### 8. Several things at once

- One entrance per container. If the panel slides in, its contents are already there; do not also stagger the children.
- Give each element a role: one lead (moves first, travels furthest), support (smaller, follows), decoration (fade only or nothing), everything else static. Two leads is a hierarchy problem motion cannot fix.
- Default to simultaneous. Sequence only when order means something (reading order, cause then effect) or overlap would look broken.
- Stagger 30 to 80ms in product UI and cap it: stagger the first five or six items and let the rest arrive with the last. Marketing heroes may use 100 to 150ms steps. Never stagger menus, dropdown rows, tab content or anything opened many times a day.
- Avoid a perfectly uniform stagger. Shrink the gaps as the group goes on and reduce travel for less important items, or it reads as a metronome.
- Parts of one component share a timing family. A drawer that opens in 500ms and resizes in 200ms reads as two objects.

### 9. Press and hover

```css
.button { transition: transform 140ms var(--ease-out); }
.button:active { transform: scale(0.97); }

@media (hover: hover) and (pointer: fine) {
  .card:hover .card-surface { transform: translateY(-2px); }
}
```

- Feedback happens on press-down, not on release. `:active`, or `pointerdown` in script.
- Press scale stays between 0.95 and 0.98. Full-width rows change background instead; a scaling row looks like the screen flexing.
- Gate hover motion behind `(hover: hover) and (pointer: fine)`, because touch leaves `:hover` stuck after a tap.
- One hover signal per element. Move a child, not the hovered element itself, or the box slides out from under a pointer near its edge and flickers. Hover never resizes or pushes a neighbour.
- Focus rings appear instantly; never transition them.
- Tooltips wait about 500 to 800ms on first hover and 0ms on keyboard focus. Once one is open, neighbours open with no delay and no animation.

### 10. Scroll, gestures, view transitions

Each of these is worth it only under conditions; details and code are in `references/scroll-gestures-transitions.md`.

- Scroll: product UI gets none. A marketing page gets at most one scroll-linked pattern, on structure rather than body text, with the finished layout as the default state so reduced motion, small screens and unsupported browsers see a complete page. Never hijack or smooth the scroll itself. Content above the fold never waits for scroll or script to become visible.
- Gestures: while the pointer is down the element tracks it one to one with no easing; on release a spring seeded with the release velocity finishes the move. Dismiss on distance or velocity, resist at boundaries instead of stopping, and keep the element catchable mid-flight.
- View transitions: use them to show that two views share an element or a direction. Keep them under about 300ms because the page cannot be interacted with while snapshots animate.

### 11. Performance

| Symptom | Likely cause and fix |
| --- | --- |
| Stutter on any device | A layout property is animating. Move to `transform` or `opacity` |
| Smooth alone, janky during navigation or load | Main thread is busy. Move the animation to CSS or WAAPI |
| Drag gets laggier as content grows | A custom property on a parent drives children. Write `transform` on the element itself |
| Frames drop in React | State is set every frame. Write to `ref.current.style` or a motion value |
| Unexpected properties animate | `transition: all`. List the properties |
| Element shifts by a pixel at start or end | Layer promotion mid-flight. Add `will-change: transform` to that element |
| Blur or shadow transition lags | Reduce blur radius; fade a pre-rendered layer instead |

- The budget is 16.7ms per frame at 60Hz and 8.3ms at 120Hz, which most phones now use.
- `will-change` is the last step, applied to the one element that animates, once you have seen the pixel shift or measured dropped frames. Each promoted layer costs memory; never put it on containers or leave it everywhere.
- Layout thrash is reading layout (`offsetHeight`, `getBoundingClientRect`) after writing styles inside a loop or handler. Batch all reads, then all writes.
- Scroll and pointer listeners are `{ passive: true }` and do their work in one `requestAnimationFrame`.
- Loops stop when off screen or when the tab is hidden.
- Measure, do not feel: record in the DevTools Performance panel with CPU throttled 4x, and check a real mid-range phone over remote debugging. A fast laptop hides nearly every problem here. If you could not measure, say which conclusions come from reading code.

### 12. Reduced motion

Ship it with the animation, not later. Reduced motion means fewer and gentler, not none: keep opacity and colour changes that explain a state, remove travel, scale, parallax, overshoot and autoplay.

```css
@media (prefers-reduced-motion: reduce) {
  .panel { transition: opacity 150ms ease; transform: none; }
  .hero * { animation: none; }
}
```

```js
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
```

- Do not use a global `* { animation-duration: 0.01ms }` reset as the only answer. It removes useful feedback and breaks code that waits for `animationend`.
- Scroll-linked and choreographed sequences collapse to their finished state. Direct manipulation (dragging) stays, since the user is producing the motion; momentum and bounce go.
- Anything that moves for more than 5 seconds on its own needs a pause control and must stop when hidden.
- Never hide content at rest in a way only script can undo. Apply the hidden start state under a `.js` class or with `@starting-style`.

## Reviewing existing animation

Inventory first: grep for `transition`, `animation`, `@keyframes`, `animate(`, `motion.`, `whileInView`, `IntersectionObserver`, `infinite`, and Tailwind `animate-` and `transition-` utilities. For each hit record element, trigger, properties, duration, easing. Then walk this list, most damaging first.

1. Fails the frequency or purpose gate (keyboard-triggered, seen all day, decorative on data). Remove it.
2. Blocks or delays interaction, or hides content until script runs.
3. No reduced-motion path; ungated hover motion; an infinite loop on a persistent element.
4. Animates layout properties, or uses `transition: all`.
5. Keyframes on something re-triggerable; cannot be interrupted.
6. `ease-in`, linear on a state change, bounce on a non-gesture, or a default keyword curve on a prominent animation.
7. Over budget: product UI above 300ms, stagger above 80ms a step or 300ms in total.
8. `scale(0)` entrance; popover growing from its centre; exit along a different path from the entrance.
9. Two layers of entrance (container and children), uniform stagger, fade-up on every section.
10. Timing values that bypass existing tokens.

When removing an animation, also remove what depended on it: an `opacity: 0` start state (or the element stays invisible), `animationend` and `transitionend` listeners, timers sized to the duration, focus moved in a completion callback, and tests that wait for the class. When reducing instead of removing, keep the same motion at a smaller size: hover lift becomes a colour change, slide becomes a 150ms fade, a loop runs once.

Report each finding as location, what the user experiences, cause, and the before and after values. Say which items you verified by running and which you inferred from code.

## Verify

Produce evidence, not an impression.

1. Slow it down: multiply durations by 5, or use the DevTools Animations panel at 10 or 25 percent, and step through. Check that origin is right, paired properties stay in sync, and nothing snaps at the end.
2. Interrupt it: re-trigger at the halfway point and reverse it.
3. Toggle reduced motion (DevTools Rendering panel, or the OS setting) and confirm the state change is still legible.
4. Record a Performance trace with 4x CPU throttle for anything scroll-linked, gesture-driven or longer than 300ms, and note dropped frames.
5. For gestures and mobile, test on a real phone. Emulation does not reproduce touch, sticky hover or 120Hz.
6. Imagine the fiftieth use today. If you would want to skip it, shorten or cut it.

Some things cannot be judged from code: a spring's bounce, whether a stagger reads as one wave, opacity against height in a reflowing list. Say so and name the exact moment to watch.

## Done when

- Every animation has a named purpose and passed the frequency gate, or was deliberately not built.
- Only `transform`, `opacity` or `clip-path` animate, apart from a short documented exception.
- Durations and curves come from the project's tokens or the tables here.
- Re-triggering mid-flight neither jumps nor stacks, and nothing blocks input.
- A reduced-motion path exists and was looked at; hover motion is pointer-gated.
- The page is complete with script disabled or the animation unsupported.
- You have stated what was verified by running (slow-motion pass, trace, device) and what still needs a human eye.
