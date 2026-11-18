# Showpiece motion

For pages whose job is to be remembered: a landing or launch page, a portfolio, an event page, a deck cover. Here the frequency gate reads the other way. The visitor sees the page once, so motion is part of what is being offered, and a page that only fades its buttons has left the work undone.

Everything in the main file still holds (properties, easing, interruption, reduced motion). This file adds what a showpiece needs on top: a budget, a scroll model, and recipes that have been run in a browser. The working whole is `page-templates/assets/showcase.html`.

## Contents

1. The budget
2. Choosing the signature moment
3. The still page comes first
4. One variable, many layers: the scroll model
5. Recipes: entrance, pinned scene, word fill, counted figures, stacking cards, marquee, tilt, magnetic button, scroll-timeline growth
6. Performance checks
7. How to look at it
8. Failure signatures

## 1. The budget

A showpiece spends in four places and nowhere else.

| Slot | What it is | Limit |
| --- | --- | --- |
| Entrance | A choreographed first screen: headline lines rising from a mask, then lead, then actions, the scene settling behind | 3 to 6 beats, the last one starting within 1 second of load, all done by 1.6 seconds; the headline readable by 400ms |
| Signature moment | One scroll-driven sequence where the page does something only this subject would do | One per page. 1.5 to 5 viewport heights of scroll. Pinned or not, it must show a different picture at the start, the middle and the end |
| Texture | Small continuous or responsive motion: reveals as sections enter, counted figures, a slow marquee, tilt or magnetic response to the pointer | Reveals 600 to 900ms, once each; at most one looping element on screen at a time; pointer response under 12 degrees or 14px |
| Rest | At least one full screen with nothing moving | Required. Motion reads as an event only next to stillness |

Durations here are longer than the product tables in the main file (800 to 1100ms reveals are normal) because nobody is waiting on them to do a task. Easing stays ease-out; a strong curve such as `cubic-bezier(0.16, 1, 0.3, 1)` carries long durations without feeling slow because most of the travel happens in the first third.

Never animate what the visitor is about to click while they are reaching for it, and never delay the primary action behind the entrance: the button is usable at its first frame.

## 2. Choosing the signature moment

Ask what changes in the subject, then let scroll be that change.

| The subject has | Scroll becomes | The scene shows |
| --- | --- | --- |
| A duration (a night, a season, a journey, a process) | Time | Light, position and labels changing together; a clock or counter that scrubs |
| A depth or height (a building, a dive, a climb, layers of a product) | Altitude | A camera moving through stacked planes at different speeds |
| An assembly (a device, a recipe, a pipeline) | Build step | Parts arriving into place and locking, one per stop |
| A before and after (a redesign, a restoration, a saving) | The wipe | A `clip-path` edge crossing the picture |
| A collection (works, places, people) | The walk past | A horizontal run of large plates moving at a different rate from the page |

If none of these is true of the subject, do not invent one. A strong entrance and a still, well-composed page beat a pinned sequence about nothing.

Write the moment as three captioned frames before building: what is on screen at 0, at the middle, at 1. If the three descriptions are the same picture with different words, it is not a sequence yet.

## 3. The still page comes first

Build the page with no motion and make that version good: every section visible, the scene composed in its opening state, the stops of the sequence laid out as ordinary content. Then add motion behind one switch.

```html
<script>
  (function (d, m) { if (!m.matches) d.classList.add('motion') })
  (document.documentElement, matchMedia('(prefers-reduced-motion: reduce)'))
</script>
```

Every moving rule is written under `.motion`. The class is absent when scripts are off, when the visitor asked for reduced motion, and in print, so those three cases get the still page for free and nothing can be left hidden by a script that failed. Entrances run from CSS `animation` alone (no "ready" class to wait for), for the same reason.

## 4. One variable, many layers: the scroll model

The script reads layout once per frame and writes one number, the progress of the sequence from 0 to 1. CSS turns that number into every opacity and transform.

```js
const stage = document.querySelector('.stage'), pin = stage.querySelector('.stage__pin');
let queued = false;
function frame() {
  queued = false;
  const s = stage.getBoundingClientRect();
  const p = Math.min(1, Math.max(0, -s.top / (s.height - innerHeight)));
  pin.style.setProperty('--p', p.toFixed(4));
}
addEventListener('scroll', () => { if (!queued) { queued = true; requestAnimationFrame(frame); } }, { passive: true });
addEventListener('resize', frame); frame();
```

```css
.motion .stage { height: 520vh; }                              /* the scroll distance */
.motion .stage__pin { position: sticky; top: 0; height: 100svh; overflow: clip; }

.stage__pin {
  --p: 0;
  /* Named ramps: 0 to 1 across a chosen stretch of the scroll. */
  --night: clamp(0, calc((var(--p) - 0.10) / 0.18), 1);
  --dawn:  clamp(0, calc((var(--p) - 0.62) / 0.22), 1);
}
.sky--night { opacity: var(--night); }
.sky--dawn  { opacity: var(--dawn); }
.ridge      { translate: 0 calc(var(--p) * var(--sink)); }     /* --sink differs per layer: that is the parallax */
.wheel      { rotate: calc(var(--p) * 236deg); }
```

A caption that is visible around one point `--c` and fades on both sides:

```css
.stop {
  opacity: clamp(0, calc((0.11 - max(var(--p) - var(--c), var(--c) - var(--p))) / 0.04), 1);
  translate: 0 calc((var(--c) - var(--p)) * 260px);
}
```

Rules that keep this model honest:

- Set the variable on the pinned element, not on `:root`. A custom property written on the root restyles the whole document every frame.
- Colour changes are crossfades between stacked layers (opacity), not animated `background` or `fill`. Translucent silhouettes over a changing sky pick up its colour for free.
- Use the individual properties `translate`, `rotate`, `scale` for scroll, so `transform` stays free for the entrance animation on the same element.
- Text that scroll swaps in and out stays real text in the DOM, in reading order. Take faded-out links out of reach (`visibility: hidden` once past their stretch) so nothing invisible can be clicked or tabbed to.
- Anything a script computes from `--p` and writes as text (a clock, a counter) updates only when its displayed value changes.

CSS scroll timelines (`animation-timeline: view()` and `scroll()`) do the same job with no script where they are supported. Use them inside `@supports (animation-timeline: view())` for effects the page is complete without, and keep the scripted variable for the signature sequence so it runs everywhere.

## 5. Recipes

All assume the `.motion` switch and `--ease-out: cubic-bezier(0.16, 1, 0.3, 1)`.

**Headline lines rising from a mask.** Split by line in the markup, not by script. The padding and negative margin stop the mask from cutting descenders and Vietnamese marks.

```html
<h1><span class="line" style="--i:0"><span>Walk into the night.</span></span>
    <span class="line" style="--i:1"><span>Wake above the cloud.</span></span></h1>
```
```css
.line { display: block; overflow: clip; padding-bottom: 0.12em; margin-bottom: -0.12em; }
.line > span { display: block; }
.motion .line > span { animation: line-in 900ms var(--ease-out) both; animation-delay: calc(var(--i) * 110ms + 120ms); }
@keyframes line-in { from { transform: translateY(110%); } to { transform: none; } }
```

**Reveal on entry, once.** Hidden state only under `.motion`; with no IntersectionObserver, show everything.

```css
.motion [data-reveal] { opacity: 0; translate: 0 32px; transition: opacity 800ms var(--ease-out), translate 800ms var(--ease-out); transition-delay: calc(var(--i, 0) * 90ms); }
.motion [data-reveal].in { opacity: 1; translate: 0 0; }
```
```js
const io = new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }, { rootMargin: '0px 0px -12% 0px', threshold: 0.15 });
document.querySelectorAll('[data-reveal]').forEach((t) => io.observe(t));
```

Reveal blocks, not every paragraph, and never the same fade-up on every section: vary by kind (a mask for headings, a `clip-path: inset(0 0 100% 0)` wipe for pictures, a count for figures).

**Words that fill in as a paragraph is read.** The script wraps each word in a span with its index and writes `--q` (0 to 1 as the paragraph crosses the screen).

```css
.motion .fill span { opacity: clamp(0.16, calc(var(--q, 0) * var(--n) - var(--i)), 1); }
```

**Counted figures.** The final value is in the markup; the script counts up to it over 1.4 seconds with an ease-out and then writes the exact formatted value. Use tabular numerals so the width does not jitter. Count only real, supplied numbers.

**Stacking cards.** No script: each card is `position: sticky` with a slightly larger `top` than the one before, so the next slides over it. Give the cards committed, different grounds; identical white cards stacking is not worth the scroll.

```css
.way { position: sticky; top: calc(2rem + var(--k) * 1.1rem); min-height: min(30rem, 68svh); }
```

**Marquee.** The list is written twice, the second half `aria-hidden`, and moves by exactly half its width. It pauses on hover and it is a wrapped, static list without `.motion`. One per page; 35 seconds or slower.

```css
.motion .track { display: flex; width: max-content; animation: marquee 44s linear infinite; }
.motion .band:hover .track { animation-play-state: paused; }
@keyframes marquee { to { transform: translateX(-50%); } }
```

**Tilt toward the pointer.** Only under `(hover: hover) and (pointer: fine)`. Follow quickly (120ms) while the pointer moves, settle slowly (600ms) when it leaves.

```css
.plate { perspective: 900px; }
.plate__art { transform: rotateX(var(--rx, 0deg)) rotateY(var(--ry, 0deg)); transition: transform 600ms var(--ease-out); }
.plate.tilting .plate__art { transition-duration: 120ms; }
```

**Magnetic button.** The same follow-fast, settle-slow pattern on `translate`, 14px at most. One button per page, the closing action; never the navigation.

**Growth tied to scroll, script-free.**

```css
@supports (animation-timeline: view()) {
  .motion .close h2 { animation: grow linear both; animation-timeline: view(); animation-range: entry 0% cover 42%; transform-origin: 0 100%; }
}
@keyframes grow { from { scale: 0.62; opacity: 0.25; } to { scale: 1; opacity: 1; } }
```

**Timings and curves that read as smooth.** Taken from the template sets this kit was built from; use them as starting values instead of guessing.

| Beat | Duration | Travel | Start | Curve |
| --- | --- | --- | --- | --- |
| Headline lines from a mask | 700 to 900ms | 110% of the line | 80 to 110ms apart | `cubic-bezier(0.16, 1, 0.3, 1)` |
| Lead, then actions | 500 to 520ms | 8 to 12px rise with fade | 80ms and 140ms after the last line | `cubic-bezier(0.23, 1, 0.32, 1)` |
| Section reveal | 600 to 800ms | 24 to 32px | children 60 to 90ms apart, at most five | the same |
| Panel, drawer or picture sliding in | 500 to 700ms | its own size | none | `cubic-bezier(0.32, 0.72, 0, 1)` |
| Scene change inside a pinned stage | 12 to 18% of the stage's scroll | crossfade or wipe | neighbours overlap by about a third | linear in scroll |

- **Unequal gaps.** A stagger with the same delay between every item reads as a machine. Shorten the gaps as the group goes on (110, 90, 70ms) or let one item lead by a clear margin.
- **Small travel.** 8 to 32px for anything that fades in. Long slides (80px and more) are what make a page feel heavy and slow.
- **Plateaus in a pinned scene.** Each picture holds for longer than it changes: give a state about 20 to 30% of the scroll at rest and 12 to 18% in transition, so a visitor who stops scrolling almost always lands on a finished frame.
- **Silence before the peak.** The screen before the signature moment has nothing moving, and the moment happens once.
- **Photograph chapters.** To change a full-bleed picture with scroll, stack the pictures and open the next with `clip-path: inset(calc((1 - var(--t)) * 100%) 0 0 0)`; it costs no layout and the still state is simply the first picture.

## 6. Performance checks

- Only `transform` and its individual properties, `opacity` and `clip-path` change per frame. Glows, blurs and grain are painted once on layers that then only move or fade.
- One scroll listener, passive, doing its work in `requestAnimationFrame`; one `getBoundingClientRect` per driven element per frame; no layout read after a style write.
- A pinned scene holds at most about ten full-screen layers. On a phone drop pointer parallax and any layer the composition survives without.
- `will-change` only on layers that move during the sequence, and not on the page as a whole.
- Heights that meet the browser chrome use `svh`, so the pin does not jump when the address bar collapses.
- Fonts are requested with `display=swap` and the entrance does not wait for them.

## 7. How to look at it

A single screenshot of a scroll-driven page shows almost nothing. Capture a strip.

1. With motion: the first screen at 2 seconds (entrance finished), then the signature sequence at 0, 25, 50, 75 and 100 percent of its scroll, then each later section a second after it enters.
2. With `prefers-reduced-motion: reduce` emulated: one full-page capture. Every section must be present and composed, with no blank bands where a reveal never fired.
3. At 390px wide: the first screen and three points of the sequence.
4. Check there is no horizontal scroll and no console error, and tab through the page once: focus must never land on something invisible.

Say plainly what a still capture cannot show (smoothness, the feel of the easing, pointer response) and name the moment the user should watch.

## 8. Failure signatures

| What you see | Cause | Fix |
| --- | --- | --- |
| A blank band in the reduced-motion or no-script page | Hidden start state not scoped to `.motion` | Move the hidden state under the switch |
| Layers stop short of one edge | The global `svg, img { max-width: 100% }` reset caps an oversized layer | `max-width: none` on scene layers |
| Text unreadable halfway through the sequence | The ground under it changed and the text colour did not | Keep copy over the part of the scene that stays dark (or light), or add a scrim that fades with the ramp |
| A caption says one time and the scrubbed clock another | Two things derived from scroll with different mappings | Drive both from the same keyframe table |
| A body sets below the horizon and is still visible | Translucent layers in front of it | Clip the sky objects at the horizon line |
| The sequence feels long | The same picture for more than one viewport of scroll | Shorten the stage, or give that stretch its own change |
| Everything moves and nothing lands | No rest, several loops, the same reveal on every block | Cut back to the budget in section 1 |
