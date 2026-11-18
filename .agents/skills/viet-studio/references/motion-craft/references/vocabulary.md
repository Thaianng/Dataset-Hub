# Motion vocabulary

Use this to turn a loose description ("the bouncy thing when the menu opens") into the exact term, so a plan, a prompt or a review names the effect precisely. Lead with the best match; when two terms are close, say how they differ.

Close pairs worth separating:

- Pop in versus bounce: pop in is a single slight overshoot on entry; bounce oscillates before settling.
- Shared element transition versus layout animation: the first connects two different elements across views; the second animates one element to its own new box.
- Clip-path versus mask: clip-path cuts a hard-edged shape; a mask can fade at the edges.
- Scroll reveal versus scroll-driven animation: a reveal fires once when the element enters; scroll-driven progress follows the scrollbar and runs backwards.
- Crossfade versus morph: a crossfade swaps two things in place by opacity; a morph changes one shape into another.

## Entrances and exits

| Term | Meaning |
| --- | --- |
| Fade in, fade out | Appears or disappears by opacity alone |
| Slide in | Enters by travelling from an edge or from off screen |
| Scale in | Grows from slightly smaller to full size, usually with a fade |
| Pop in | Scale in with a small overshoot |
| Reveal | Content uncovered progressively by a clip or mask |
| Enter, exit | The motion an element plays when it is added or removed |

## Sequencing and timing

| Term | Meaning |
| --- | --- |
| Keyframes | Named points in an animation that the browser interpolates between |
| Tween, interpolation | The generated in-between frames |
| Stagger | Several items starting one after another with a small delay |
| Orchestration, choreography | Deliberate timing of several animations so they read as one move |
| Delay, duration | Time before the start; time from start to end |
| Fill mode | Whether the first or last frame's styles apply before or after the run |
| Stepped animation | Progress in discrete jumps rather than continuously, like a counter flipping |
| Lead, support, decoration | Roles in a group: what moves first and furthest, what follows, what only fades |

## Movement and transforms

| Term | Meaning |
| --- | --- |
| Translate | Move along an axis |
| Scale | Grow or shrink |
| Rotate | Turn around a point |
| Skew | Shear out of rectangular shape |
| 3D tilt, flip | Rotation around the X or Y axis for depth |
| Perspective | How strong the 3D effect is; lower values exaggerate depth |
| Transform origin | The anchor a scale or rotation grows or turns from |
| Origin-aware animation | A popover that grows out of its trigger instead of from its own centre |

## Between states

| Term | Meaning |
| --- | --- |
| Crossfade | One element fades out as another fades in at the same place |
| Continuity transition | A change that visibly connects before and after so the user stays oriented |
| Morph | One shape turns into another |
| Shared element transition | An element travels and resizes from its place in one view to its place in the next |
| Layout animation | An element animates to its new size or position instead of snapping |
| FLIP | First, Last, Invert, Play: measure both boxes, then animate a transform between them |
| Accordion, collapse | A section expands and contracts its height |
| Direction-aware transition | Forward slides one way, back slides the other |

## Scroll and navigation

| Term | Meaning |
| --- | --- |
| Scroll reveal | Element eases into place once as it enters the viewport |
| Scroll-driven animation | Progress tied directly to scroll position |
| Scrubbing | Moving a timeline (often a video) back and forth with the scroll |
| Pinned section | Content held in place by `position: sticky` while a tall track scrolls past |
| Parallax | Layers moving at different speeds to suggest depth |
| Scroll-jacking | Script taking over scroll speed or direction; avoid |
| Page transition | Motion between routes |
| View transition | The browser animating between snapshots of two states or pages |

## Feedback and interaction

| Term | Meaning |
| --- | --- |
| Hover effect | Visual change under the cursor |
| Press feedback | Slight scale-down or tone change while pressed |
| Hold to confirm | A fill that progresses while a button is held |
| Drag | Moving an element by grabbing it |
| Drag to reorder | Items shift to make room as one is dragged through a list |
| Swipe to dismiss | Dragging an element off screen to close it |
| Rubber-banding | Increasing resistance and snap-back past a boundary |
| Momentum projection | Using release velocity to predict where a flick would come to rest |
| Velocity hand-off | Seeding the release animation with the finger's speed |
| Snap point, detent | A resting position a dragged element settles to |
| Shake, wiggle | Quick side-to-side jitter signalling a rejected input |
| Ripple | A circle expanding from the tap point |

## Easing

| Term | Meaning |
| --- | --- |
| Easing | How speed changes over the course of an animation |
| Ease-out | Fast start, slow end; the default for interface motion |
| Ease-in | Slow start, fast end; feels sluggish on interface elements |
| Ease-in-out | Slow, fast, slow; for something travelling across the screen |
| Linear | Constant speed; for progress, marquees and scrubbed motion |
| Cubic-bezier | A custom curve defined by two control points |
| Overshoot | Passing the target and coming back |

## Springs

| Term | Meaning |
| --- | --- |
| Spring | Motion from simulated physics instead of a fixed curve |
| Stiffness, tension | How hard the spring pulls to its target; higher is snappier |
| Damping | How quickly it settles; lower means more oscillation |
| Mass | Perceived weight; more mass is slower |
| Bounce | Designer-friendly overshoot amount, 0 for none |
| Damping ratio | 1 is critically damped (no overshoot); below 1 overshoots |
| Perceptual duration | How long a spring looks like it takes, though it keeps micro-settling |
| Interruptible | Can be redirected mid-flight without restarting or jumping |

## Loops and ambient motion

| Term | Meaning |
| --- | --- |
| Marquee | Content scrolling continuously in a loop |
| Loop, alternate | Repeats from the start; or plays forward then backward |
| Pulse | Gentle repeating scale or opacity change |
| Float | Slow continuous drift |
| Orbit | One element circling another |
| Idle animation | Motion that plays while waiting for interaction |

## Polish effects

| Term | Meaning |
| --- | --- |
| Blur | Softening a transition seam or an element |
| Clip-path wipe | A hard-edged window growing or sliding to uncover content |
| Mask | Hiding parts of an element through a shape or gradient, with soft edges |
| Before and after slider | A draggable divider wiping between two overlaid images |
| Line drawing | An SVG path that draws itself |
| Text morph | Characters animating individually when a value changes |
| Skeleton, shimmer | A placeholder in the content's shape, with a moving sheen |
| Number ticker | Digits counting or rolling to a value |
| Tabular numerals | Fixed-width digits so changing numbers do not jitter |
| Typewriter | Text appearing one character at a time |

## Performance terms

| Term | Meaning |
| --- | --- |
| Frame budget | Time available per frame: 16.7ms at 60Hz, 8.3ms at 120Hz |
| Jank, dropped frame | Visible stutter when a frame misses its deadline |
| Compositing | Moving or fading an existing layer on the GPU without layout or paint |
| Layer promotion | Giving an element its own compositor layer |
| `will-change` | A hint to promote a layer ahead of time |
| Layout thrashing | Alternating style writes and layout reads so the browser recalculates repeatedly |
| Main thread | Where script, style and layout run; a busy one delays script-driven animation |

## Principles referred to by name

| Term | Meaning |
| --- | --- |
| Frequency of use | The more often something is seen, the shorter and subtler it should be |
| Spatial consistency | Things leave the way they came and keep their identity across states |
| Anticipation | A small wind-up opposite to the coming move |
| Follow-through | Parts settling slightly after the main motion stops |
| Squash and stretch | Deforming a shape to convey weight and speed |
| Perceived performance | Motion that makes a wait feel shorter without changing its length |
| Reduced motion | The user's request for fewer and gentler animations |
