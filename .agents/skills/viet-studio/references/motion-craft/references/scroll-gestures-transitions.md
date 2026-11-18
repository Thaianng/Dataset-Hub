# Scroll, gestures and view transitions

## Contents
1. Scroll-driven motion: when it is worth it
2. CSS scroll timelines
3. Pinned sequences
4. Scroll progress in script
5. Scrubbed video and image sequences
6. Pacing a long scroll page
7. Gestures: the two phases
8. Drag to dismiss, complete example
9. Gesture details and touch checklist
10. View transitions

## 1. Scroll-driven motion: when it is worth it

Worth it when the content has a real sequence (steps of a process, a before and after, one product seen from several angles) and scrolling through it explains something a static layout cannot. Not worth it as decoration, on product UI, or when the page is mostly text someone came to read.

Budget for a page that qualifies:

- One scroll-linked pattern per page. Two compete for the same attention.
- Structure moves, prose does not. Targets are a pinned section, one display heading, a thin progress rule, figures. Body text never moves at a different speed from the page.
- The finished layout is the base CSS. All choreography sits inside feature and preference queries, so reduced motion, small screens and unsupported browsers get the complete page.
- The browser owns the scroll. No scroll-jacking, no smooth-scroll library, no wheel listeners that call `preventDefault`. Pin with `position: sticky` only.
- A scrubbed sequence shows a sensible state at both ends and runs backwards on the way up.
- At most two video scrubs on a page; video is the heaviest thing you can add.
- Everything is linear with respect to scroll. An easing curve detaches the page from the user's hand.

Choosing the mechanism:

| Need | Mechanism |
| --- | --- |
| Fire once when something comes into view | `IntersectionObserver` (recipe in `recipes.md`) |
| Progress tied to scroll, CSS only | `animation-timeline: view()` or `scroll()` |
| Several elements driven by one pinned section | A named `view-timeline` on the tall track |
| Values CSS cannot express, video, canvas | Passive scroll read into one `requestAnimationFrame` |

## 2. CSS scroll timelines

```css
/* base: fully drawn, no animation */
.statement { }

@supports (animation-timeline: view()) {
  @media (prefers-reduced-motion: no-preference) and (min-width: 40rem) {
    .statement {
      animation: wipe linear both;
      animation-timeline: view();
      animation-range: entry 20% cover 45%;
    }
    @keyframes wipe {
      from { clip-path: inset(0 100% 0 0); }
      to   { clip-path: inset(0 0 0 0); }
    }
  }
}
```

Rules that save an hour of confusion:

- Declare `animation-timeline` and `animation-range` after the `animation` shorthand. The shorthand resets both.
- `view()` tracks the element through the viewport; `scroll(root)` tracks the whole document. Range names: `entry` (crossing the bottom edge in), `contain` (fully inside), `cover` (from first pixel in to last pixel out), `exit`.
- Give the animation `linear` timing and `both` fill.
- Support is still uneven across engines, so the `@supports` guard is not optional. Without support the visitor sees the base state, which is the finished page.
- Animate `transform`, `opacity` and `clip-path` only; a scroll-linked layout animation runs layout on every scroll frame.

Reading progress as a hairline:

```css
.progress { position: fixed; inset: 0 auto 0 0; width: 2px; transform-origin: top; transform: scaleY(0); background: currentColor; }
@supports (animation-timeline: scroll()) {
  @media (prefers-reduced-motion: no-preference) {
    .progress { animation: grow linear both; animation-timeline: scroll(root); }
    @keyframes grow { to { transform: scaleY(1); } }
  }
}
```

## 3. Pinned sequences

A tall track sets how long the pin lasts; a sticky child stays in view while the track scrolls past. Elements inside a stuck pane are not moving, so they cannot drive their own `view()` timeline. Name the track's timeline and let the children consume slices of it.

```html
<section class="chapter">
  <div class="chapter-pin">
    <h2>How it works</h2>
    <ol class="steps"><li>Collect</li><li>Sort</li><li>Publish</li></ol>
  </div>
</section>
```

```css
.chapter { min-height: 280vh; }                 /* track length is the pin duration */
.chapter-pin { position: sticky; top: 4rem; }

@supports (animation-timeline: view()) {
  @media (prefers-reduced-motion: no-preference) and (min-width: 40rem) {
    .chapter { view-timeline: --chapter block; }
    .steps li { animation: step linear both; animation-timeline: --chapter; }
    .steps li:nth-child(1) { animation-range: contain 5% contain 30%; }
    .steps li:nth-child(2) { animation-range: contain 30% contain 55%; }
    .steps li:nth-child(3) { animation-range: contain 55% contain 80%; }
    @keyframes step { from { opacity: 0.2; transform: translateY(8px); } }
  }
}
@media (max-width: 40rem), (prefers-reduced-motion: reduce) {
  .chapter { min-height: 0; }
  .chapter-pin { position: static; }
}
```

- Inactive steps dim to 0.2, they do not disappear: the text stays readable at every scroll position.
- Roughly 60 to 100vh of track per step. A pin with nothing changing is dead scroll and reads as a broken page.
- If a sticky header exists, offset `top` by its height; two elements stuck at `top: 0` slide under each other.
- `position: sticky` fails silently when an ancestor has `overflow: hidden` or `auto`. Use `overflow: clip` on that ancestor.

## 4. Scroll progress in script

Use when CSS cannot express the effect. Scroll events only record a target; a single frame callback does the work.

```js
function scrollProgress(section, onProgress) {
  let ticking = false;
  function measure() {
    ticking = false;
    const rect = section.getBoundingClientRect();
    const total = rect.height - innerHeight;
    const p = total > 0 ? Math.min(Math.max(-rect.top / total, 0), 1) : 0;
    onProgress(p);
  }
  function onScroll() {
    if (!ticking) { ticking = true; requestAnimationFrame(measure); }
  }
  addEventListener("scroll", onScroll, { passive: true });
  addEventListener("resize", onScroll, { passive: true });
  measure();
  return () => { removeEventListener("scroll", onScroll); removeEventListener("resize", onScroll); };
}
```

- One read (`getBoundingClientRect`) then writes; never interleave reads and writes across several elements in the same frame.
- Write `transform` and `opacity` on the elements that move. If you publish progress as a custom property, set it on the smallest element that needs it: custom properties inherit, so changing one on a large container recalculates style for every descendant on every frame.
- Start observing with an `IntersectionObserver` and stop when the section leaves, so off-screen sections do no work.
- Under reduced motion, call `onProgress(1)` once (or whichever value is the finished layout) and attach no listener.

## 5. Scrubbed video and image sequences

A video whose `currentTime` follows scroll. It fails in three predictable ways: the file was encoded for playback, the playhead is written one to one, or the phone never decodes a frame.

Encoding. A normal web encode has a keyframe every 2 to 5 seconds, and a seek has to decode forward from the previous keyframe, so scrubbing feels like dragging through mud although playback is perfect. Encode with dense keyframes and no audio (commands shown for the user to run):

```bash
# desktop: 1080p, a keyframe every 8 frames
ffmpeg -i in.mp4 -an -vf "scale=-2:1080:flags=lanczos,format=yuv420p" \
  -c:v libx264 -profile:v high -preset slow -crf 20 \
  -g 8 -keyint_min 8 -sc_threshold 0 -movflags +faststart out.mp4

# phone: 720p, a keyframe every 4 frames, slightly higher crf
ffmpeg -i in.mp4 -an -vf "scale=-2:720:flags=lanczos,format=yuv420p" \
  -c:v libx264 -profile:v high -preset slow -crf 24 \
  -g 4 -keyint_min 4 -sc_threshold 0 -movflags +faststart out-m.mp4
```

Dense keyframes cost file size, and grain or particles cost double; raise `crf` by 2 or 3 for such footage. Keep clips to a few seconds.

Playhead. Wheel and trackpad events arrive unevenly, so writing `currentTime` directly reproduces every gap as a stutter. Scroll sets a target, and a frame loop walks the current value towards it.

```html
<video class="scrub" muted playsinline preload="auto" poster="poster.jpg"></video>
```

```js
async function scrubVideo(video, section, { src, lerp = 0.18 } = {}) {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Load the whole file as a blob so seeking never waits on range requests.
  video.src = URL.createObjectURL(await (await fetch(src)).blob());
  await new Promise((resolve) => video.addEventListener("loadedmetadata", resolve, { once: true }));

  let target = 0, current = 0;
  scrollProgress(section, (p) => { target = p; });

  // iOS does not paint a frame for a video that has never played.
  const prime = () => video.play().then(() => video.pause()).catch(() => {});
  addEventListener("touchstart", prime, { once: true, passive: true });
  addEventListener("pointerdown", prime, { once: true, passive: true });

  (function loop() {
    current += (target - current) * (reduce ? 1 : lerp);
    const t = current * (video.duration - 0.05);
    if (!video.seeking && Math.abs(video.currentTime - t) > 0.01) video.currentTime = t;
    requestAnimationFrame(loop);
  })();
}
```

- Skip the write while `video.seeking` is true, and ignore changes below about a hundredth of a second, or you queue seeks faster than the decoder can serve them.
- 0.18 per frame is a good default; lower it slightly for touch, where momentum already smooths the input. Under reduced motion show the poster, or use 1 (no smoothing).
- Serve separate phone and desktop files, chosen by `matchMedia`, and compose the phone clip in portrait rather than cropping the wide one.
- Fetching as a blob needs `http://`; it fails from `file://`. Open the page through a local server when testing.
- Headless or emulated browsers cannot reproduce a phone's decoder, autoplay policy or Low Power Mode. Check scrubbed video on a real iPhone and a mid-range Android before calling it done.
- Always ship a `poster`, and pause the frame loop with an `IntersectionObserver` when the section is off screen.

Image sequence on canvas is the alternative when seeking is unreliable or frames must be exact: export 60 to 150 WebP frames, preload them, and draw frame `Math.round(p * (count - 1))` with `drawImage`. It is heavier to download and lighter to scrub. Choose it for short, precise product spins; choose video for long atmospheric footage.

## 6. Pacing a long scroll page

Scroll distance is the only clock this medium has.

- Total length 8 to 14 viewport heights. A page that needs 20 has too many sections, not too little room.
- People remember one peak and the ending. Give the peak the most scroll room, the best asset and a quiet section in front of it. Three peaks flatten each other.
- If two adjacent sections produce the same feeling, one is filler.
- Short sections with hard cuts read as pace; a long pin with one idea reads as held attention; an empty viewport before a reveal reads as anticipation only if you meant it.
- Compress the administrative parts (specifications, FAQ, logistics). They are information; do not spend pinned scroll on them.
- The last screen must be able to stand still with content on it. A sequence that fades to an empty stage reads as a page that failed.
- Pointer-driven extras (parallax from the cursor, velocity-reactive grain) are seasoning: one per page, gated to `(hover: hover) and (pointer: fine)`, off under reduced motion, never the thing that carries meaning.

Check by scrolling top to bottom once at reading speed and writing one word per section for what it did. Sections with no word are the findings.

## 7. Gestures: the two phases

A gesture is direct manipulation. While the pointer is down, the element is the finger. When it lifts, physics takes over.

Track phase (pointer down):

- Position maps one to one to the pointer. No easing, no duration, no spring: a spring during tracking makes the element trail the finger.
- Respect where the user grabbed. Record the offset on `pointerdown`; never snap the element's centre to the pointer.
- Start from the element's current on-screen position, so grabbing it mid-animation continues from where the eye sees it instead of jumping.
- Write `transform` directly on the dragged element. No framework state per move event and no custom property on a parent.
- Past a boundary, follow with increasing resistance instead of stopping dead:

```js
function rubberband(overshoot, dimension, constant = 0.55) {
  return (overshoot * dimension * constant) / (dimension + constant * Math.abs(overshoot));
}
```

Release phase (pointer up):

- Decide from where the gesture was going, not where it stopped. Project the resting point from the release velocity, then choose the nearest target:

```js
// velocity in px per second; 0.998 feels like native scroll, 0.99 is snappier
function project(velocity, decelerationRate = 0.998) {
  return ((velocity / 1000) * decelerationRate) / (1 - decelerationRate);
}
```

- The simpler rule, when you do not project: dismiss if distance passes 40 to 50 percent of the travel or if release speed passes a threshold (about 0.11 px per ms for a small toast, about 500 px per s for a sheet). Distance-only thresholds make a flick feel ignored.
- Finish with a spring seeded with the release velocity so there is no seam between dragging and animating. If the component is CSS-only, a transition with the sheet curve is the acceptable substitute. Never a keyframe animation.
- Overshoot is allowed only here, because the user applied force. The same element closed by a button gets none.
- Clamp overshoot when dismissing past a screen edge, or the element springs back into view for a frame.
- Snap-back after a failed threshold is fast. A slow return feels like the interface arguing.
- Linked values (backdrop opacity, the page scaling behind a sheet) derive from the drag position, not from a second animation. Two animations drift apart the moment the gesture reverses.

## 8. Drag to dismiss, complete example

A bottom sheet in plain script. For a production drawer prefer an established component; this shows every moving part.

```css
.sheet { touch-action: none; transform: translateY(0); }
.sheet[data-settling] { transition: transform 300ms cubic-bezier(0.32, 0.72, 0, 1); }
```

```js
function dragToDismiss(sheet, backdrop, onClose) {
  let pointerId = null, startY = 0, base = 0, y = 0, samples = [];
  const height = () => sheet.offsetHeight;

  const currentY = () => new DOMMatrixReadOnly(getComputedStyle(sheet).transform).m42;
  function render() {
    sheet.style.transform = `translateY(${y}px)`;
    if (backdrop) backdrop.style.opacity = String(1 - Math.min(Math.max(y / height(), 0), 1));
  }

  sheet.addEventListener("pointerdown", (e) => {
    if (pointerId !== null || e.target.closest("button, a, input, [data-no-drag]")) return;
    pointerId = e.pointerId;
    sheet.setPointerCapture(pointerId);
    base = currentY();                       // continue from where it is on screen
    sheet.removeAttribute("data-settling");
    startY = e.clientY; y = base; samples = [{ t: e.timeStamp, y: e.clientY }];
  });

  sheet.addEventListener("pointermove", (e) => {
    if (e.pointerId !== pointerId) return;
    const delta = base + (e.clientY - startY);
    y = delta >= 0 ? delta : -rubberband(-delta, height());   // upward past the top resists
    samples.push({ t: e.timeStamp, y: e.clientY });
    if (samples.length > 5) samples.shift();
    render();
  });

  function release(e) {
    if (e.pointerId !== pointerId) return;
    pointerId = null;
    const first = samples[0], last = samples[samples.length - 1];
    const dt = Math.max(last.t - first.t, 1);
    const velocity = ((last.y - first.y) / dt) * 1000;         // px per second
    const dismiss = e.type !== "pointercancel" && y + project(velocity, 0.99) > height() * 0.5;
    sheet.setAttribute("data-settling", "");
    y = dismiss ? height() : 0;
    render();
    if (dismiss) sheet.addEventListener("transitionend", onClose, { once: true });
  }
  sheet.addEventListener("pointerup", release);
  sheet.addEventListener("pointercancel", release);
  sheet.addEventListener("lostpointercapture", (e) => { if (pointerId !== null) release(e); });
}
```

What each part is for: the `pointerId` guard ignores a second finger; pointer capture keeps the drag alive outside the element's bounds; `currentY()` makes it catchable mid-settle; the sample window gives a release velocity that one event cannot; `pointercancel` and lost capture always clear the dragging state so the next touch works. With a spring library, replace the `data-settling` transition with a spring given `velocity`.

## 9. Gesture details and touch checklist

- Require about 10px of movement before committing to an axis, then track. Inside a scroller, declare the axis you own: `touch-action: pan-y` on a horizontal carousel (the browser keeps vertical), `pan-x` on a vertical drag handle, `none` only on a surface that truly handles everything.
- Prefer native scroll snapping (`scroll-snap-type: x mandatory`) to a hand-built carousel; the browser's physics are better than yours.
- Interactive children do not start a drag.
- Hit targets are at least 44 by 44 CSS px; enlarge small ones with an invisible pseudo-element rather than growing the visual.
- Every drag action needs a single-pointer alternative (a close button, arrow buttons) and a keyboard path. That is a WCAG 2.2 AA requirement, not a nicety.
- An idle hint that invites a gesture waits a couple of seconds before its first run, repeats rarely (every 6s or so), and stops as soon as the user interacts.
- Reduced motion keeps tracking and removes momentum, bounce and decorative follow-through; settle with a short fade or a direct jump.
- Test on a real phone through the dev server's LAN address. Trackpad emulation misrepresents touch, and a 60Hz monitor hides roughness a 120Hz phone shows.

## 10. View transitions

The browser snapshots the old and new states and animates between them. Use it for continuity (this thumbnail is that hero image) and direction (deeper, back), not as a blanket page fade.

What each pattern communicates, in the order to add them:

| Pattern | Says |
| --- | --- |
| Shared element | Same thing, going deeper |
| Content replacing a loading placeholder | Data arrived |
| List reorder with stable identity | Same items, new arrangement |
| Enter or exit of a panel | Something appeared or left |
| Directional page slide | A new place in a hierarchy or ordered sequence |

Tab-to-tab and other lateral moves get a plain crossfade or nothing; a directional slide there implies depth that does not exist. Background refreshes get nothing.

Same-document, plain script:

```js
function swap(update) {
  if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    update();
    return;
  }
  document.startViewTransition(update);
}
```

```css
.thumb.is-active { view-transition-name: hero; }   /* set on exactly one element at a time */
.detail-image    { view-transition-name: hero; }

::view-transition-group(hero) { animation-duration: 280ms; animation-timing-function: cubic-bezier(0.77, 0, 0.175, 1); }
::view-transition-old(root), ::view-transition-new(root) { animation-duration: 180ms; }
```

Cross-document, for static multi-page sites, with no script at all:

```css
@view-transition { navigation: auto; }
@media (prefers-reduced-motion: reduce) {
  ::view-transition-group(*), ::view-transition-old(*), ::view-transition-new(*) { animation: none !important; }
}
```

Both pages opt in with the same rule and give matching elements the same `view-transition-name`. Browsers without support navigate normally.

Pitfalls:

- A `view-transition-name` must be unique among rendered elements at the moment of capture. For lists, assign the name only to the item being opened, or generate one per id. Two elements with one name cancels the whole transition.
- While snapshots animate, the page beneath is not interactive and does not scroll. Keep durations under about 300ms.
- Snapshots are flat images: `border-radius` and `overflow` clipping must be on the named element itself or the corners vanish mid-flight; a `backdrop-filter` surface may flicker.
- Do not fade the outgoing page while a shared element is morphing out of it, or the source dissolves under the morph. Slide or hold instead.
- A callback passed to `startViewTransition` must leave the DOM in its new state synchronously or return a promise that resolves when it is.
- Rapid updates are batched: A to B to C can render as A to C.

In React, the `<ViewTransition>` component wraps this API and animates only updates made inside `startTransition`, `useDeferredValue` or a Suspense reveal; plain `setState` does not animate. Give shared elements matching `name` props, set `default="none"` on boundaries that should react only to specific triggers, and remember that browser back and forward carry no transition type, so type-keyed directional slides fall back to the default there. Check which React release your project runs before relying on it, and see `react-patterns` for the surrounding React guidance.
