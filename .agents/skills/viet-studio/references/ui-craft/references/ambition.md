# Ambition: quiet, expressive, showpiece

Read this at intake to set the level, and again when writing the plan for any expressive or showpiece page. It defines the three levels, the six lines of the wow budget with thresholds, where the wow is allowed to come from, and what does not count.

Avoiding the tells of generated UI removes the wrong things. It does not add anything, and a page built only by avoidance comes out polite: a pale ground, one small accent, boxes in a grid, nothing moving. On a tool that is correct. On a landing page it is the other way to fail, because nobody remembers it.

## Contents

1. The three levels
2. Choosing the level
3. The wow budget
4. Where the wow comes from
5. What does not count
6. Guardrails at every level
7. Two worked budgets
8. Checking it

## 1. The three levels

| Level | Default for | What it means |
| --- | --- | --- |
| Quiet | dashboards, tools, admin, settings, forms, docs, articles | The interface steps back. Colour is restrained, type is modest, motion only answers an action (100 to 200ms state changes). Character lives in precision and in the frame. |
| Expressive | marketing and landing pages, portfolios, launch and event pages, deck covers, an app's welcome screen | The page makes one strong statement and stages it: display type at real scale, a ground that commits, layered composition, a choreographed entrance and one scroll sequence. |
| Showpiece | a brand or product launch, a campaign, a portfolio piece that must impress, or any brief that says so | Everything in expressive, pushed: a signature set piece that owns the first screens, colour owning most of the page, a second set piece further down, and motion designed as one continuous performance. |

Expressive is the default for its kinds. A landing page must not come out quiet unless the brief asks for quiet.

## 2. Choosing the level

1. Start from the kind of surface (the table above).
2. Raise to showpiece when the user asks in words such as "wow", "stunning", "impressive", "cinematic", "ấn tượng", "hoành tráng", "nổi bật", "thật đã mắt", or when the page is itself the launch of a brand or product.
3. Lower to quiet when the user asks for "minimal", "simple", "calm", "tối giản", "đơn giản", when the audience is in a hurry or under stress (a payment, an emergency, a public service), or when the page is mostly a form or a long read.
4. A locked design system (`DESIGN.md`) sets the palette and type, not the level. An expressive page inside a quiet system gets its force from scale, composition, imagery and motion in the system's own colours.
5. One product has several levels. The landing page is expressive; the app behind the sign-in is quiet; the docs are quiet. Inside an expressive page, the form, the pricing table and any long text section stay calm so the set pieces have something to stand against.
6. Write the level as the first line of the plan, with the reason. If it was inferred, say so, so the user can change it in one word.

## 3. The wow budget

For expressive and showpiece, the plan carries six extra lines. Each must be written for this subject: if a line would read the same for a competitor, it is not filled in yet.

### a. The signature moment

One sentence describing the single frame a visitor would screenshot. Name what is in it, at what size, on what ground.

- Do: "Tomorrow's departure board fills the first screen in 84px figures on deep sea green, the next sailing counting down."
- Don't: "A bold, immersive hero with striking visuals." That describes no frame.
- It is the subject at its best, staged: the real product working at hero size, the photograph that is the place, the object cropped huge, a number or a date as a poster, a map or timeline that draws itself.
- Showpiece adds a second, different set piece in the lower half so the page does not peak in the first screen.

Test: describe the frame to someone without showing it. If they could sketch it, it is specific enough.

### b. Scale contrast, with numbers

State the display size against the body size at 1440px and at 390px.

| Level | Display against body at 1440 | At 390 | Also |
| --- | --- | --- | --- |
| Quiet | 2:1 to 3:1 (32px to 48px on 16px) | 1.75:1 to 2.25:1 | |
| Expressive | `h1` 72 to 96px; one oversize element at 9rem (144px) or more | `h1` 38 to 44px; the oversize element fitted to the width | the oversize element spans at least 60% of the viewport's width or height |
| Showpiece | the same `h1`; the oversize element at 12 to 26rem, or a scene that fills the screen | the same | something bleeds off an edge on purpose |

- **One oversize element, not a loud page.** The ratio that matters is between that one element and everything else. Headings stay in the ordinary scale at weight 300 to 600; when every heading is 120px and heavy the page shouts and the eye has nowhere to rest. This was the main fault in this kit's first showpiece pages, and it is what the studied template sets avoid.
- Contrast needs both ends. Set something small and exact right beside the huge thing: a 13px caption under a 160px word, a fine rule beside a full-bleed photograph.
- Scale is not only type. A product screen at 1200px wide instead of 560px in a frame, a single photograph at full viewport, one figure of a table set at display size.
- The oversize element is short: one to three words, a figure, a price. A sentence-length headline is set at `h1` size and something else carries the scale.
- Display type keeps the floor: line-height 1.15 or more for Vietnamese stacked marks, `text-wrap: balance`, no overflow at 320px (use `clamp()` with a rem term, and test the longest word).

### c. Committed colour

Name the ground that commits and how much of the page it owns.

- Expressive: at least one full-bleed region, a whole screen tall, on a saturated or dark ground (the first screen, or the signature section), plus one more band of the same colour lower down so it reads as the page's colour and not a one-off.
- Showpiece: colour owns half the page or more, or the ground changes as the story turns (two or three grounds, each a whole chapter, never a stripe per section).
- What does not qualify: a grey-white page with one small accent on buttons and links. That is the quiet posture and reads as a template on a landing page.
- The ground is solid, photographic or drawn. A gradient is allowed when it depicts something (a sky at a stated hour, heat, depth of water) and is built from the palette; a gradient because the area felt empty is the tell.
- Ink, lines and the accent are re-derived for each ground, and contrast is computed on each (see `colour.md`). A committed ground is the commonest place for body text to drop under 4.5:1.

### d. Depth

Say what the planes are and how they overlap.

- At least three planes in the signature frame: a ground, the subject, and type or an object in front. Things overlap: type runs over the image, the image breaks the container edge, an object crosses the boundary between two sections.
- The material is real imagery or drawn art made for this subject: a supplied photograph used large and cropped hard; inline SVG drawn for the page (a map, a cross-section, the product's geometry, a pattern taken from the subject); the product interface built in HTML; data drawn as a picture.
- With no photographs supplied, draw. An SVG illustration specific to the subject beats an empty tinted box, and a slot with stated dimensions beats a stock picture (see `imagery-and-icons.md`).
- What does not qualify: flat boxes in a grid, the same card repeated, a screenshot floating in a tilted frame with a soft shadow, frosted-glass panels over a blurred blob.
- Shadows only where something is physically above something else. Depth comes mainly from overlap, scale and occlusion, not from blur.

### e. Motion

Three parts, each written as what happens, not as an adjective.

1. **A choreographed entrance** for the first screen: three to six beats in a fixed order (ground, subject, headline, action), staggered 40 to 80ms, the whole thing over within about 1.2 seconds, and the headline readable from the first frame.
2. **One scroll-driven sequence** tied to the subject: the route draws as its section passes, the product assembles, the year counter runs through the timeline, the photograph opens from a slit to full bleed. It runs over one and a half to three viewport heights, scrubs with the scroll in both directions, and never changes the scroll's speed or direction.
3. **Pointer response** on the signature object: it answers hover, drag or tilt in a way that reveals something (a route lights its row, a layer lifts to show what is under it). On touch the same thing answers tap or drag; nothing important depends on hover.

Build all three from the sibling skill `motion-craft`: its `references/showpiece.md` (`motion-craft/references/showpiece.md`) has the patterns, timings and code. This file only decides what the motion is for.

Showpiece adds continuity: sections hand off to each other (a shape from one becomes the ground of the next), and the second set piece has its own sequence.

Limits that keep it from turning into noise: animate `transform`, `opacity` and `clip-path` only; one thing moves at a time unless they move as a group; text meant to be read never moves while it is being read; nothing loops forever in view of body text.

### f. The still state

Describe what the page looks like with reduced motion, and with JavaScript off. Design it first: it is the poster the motion departs from and returns to.

- Every sequence rests in its end state or its most informative frame: the board complete, the route fully drawn, the object in its best pose.
- Nothing waits at `opacity: 0` for a script. The CSS default is the composed state; scripts add the starting positions.
- Pinned sections fall back to normal flow. A scrubbed sequence becomes a static composition or a short series of stills.
- Pointer effects simply do not happen; no information lives only in them.

If the still state is weak, the page was leaning on movement to hide a composition problem. Fix the composition.

## 4. Where the wow comes from

It comes from the subject, shown at a scale and with a confidence the visitor did not expect.

| Subject | Likely signature |
| --- | --- |
| Software or a tool | the product itself, live and operable, at hero size, doing its most impressive real thing |
| A place (venue, hotel, restaurant, town) | one photograph at full bleed with the name set into it; a map drawn for the page |
| A physical product | the object huge and cropped, turning or exploding into parts on scroll |
| A service with data (transport, weather, finance) | live figures at display size; a diagram that draws |
| A person or studio | the work at full bleed, one piece per screen; the name at poster scale |
| An event | date and place as a poster; the line-up as typography |
| A story or history | a timeline or map that advances with the scroll; documents and portraits as layered planes |
| Food and drink | the dish or the pour, macro, on a ground taken from it |
| A cause or report | one number or one sentence, alone, on a full ground |

When the brief supplies no strong material, ask for it once (it is the first intake question). If none exists, the signature is typographic or drawn, and the handover says which real asset would lift it most.

## 5. What does not count

Effects that can be pasted onto any page are decoration, and most are in the tells catalogue for that reason. They do not buy wow at any level.

| Fake wow | Why it fails | What to do instead |
| --- | --- | --- |
| Gradient mesh, aurora or blurred orbs behind the hero | the same on every subject | a ground taken from the subject: a colour, a photograph, a drawing |
| Frosted-glass cards, glowing borders, neon edges | stock depth | real overlap of real things |
| Particles, floating 3D blobs, a spinning abstract shape | says nothing about the subject | the subject's own object or data, moving for a reason |
| Fade-and-rise on every section | motion as wallpaper | one entrance and one sequence, written for this page |
| Typing headlines, counting-up statistics, cursor followers | attention without content | the headline readable at once; numbers in sentences |
| Parallax or tilt applied to everything | uniform effect | depth in one composed scene |
| A preloader with a percentage | makes the visitor wait for decoration | load the still state first; enhance when ready |
| Scroll hijacking, forced snap, horizontal scroll for ordinary content | takes control from the reader | pin and scrub; the scrollbar keeps its meaning |

The test for any effect: put a competitor's name on it. If it still works, it is not this page's wow.

## 6. Guardrails at every level

- The whole floor in the skill's main file still holds: contrast on every ground, visible focus, no sideways scroll from 320px to 1920px, 44px targets, nothing invented.
- The first screen at 1280x800 still says what this is and shows the action, even when a set piece owns it. A beautiful first screen that hides the subject is a poster for nothing.
- Performance is part of the effect. The largest element of the first screen is in the HTML and paints without waiting for a script or an animation; hero images are sized and compressed (under about 300KB, with `width` and `height`); video is muted, short, has a poster frame, and never blocks the text; the page stays responsive while sequences run. A sequence that stutters is worse than none.
- Motion code loads after the content and fails safe: if the script errors, the still state remains.
- Phones get a composed version, not a shrunken one: fewer planes, the same signature, sequences shortened or replaced by stills when they cannot run smoothly.
- Calm zones stay calm: forms, pricing, legal, long text. Wow is contrast, and it needs quiet beside it.

## 7. Two worked budgets

Expressive, a coastal ferry operator's landing page:

```text
Ambition  expressive (public landing page; inferred)
Moment    tomorrow's departure board fills the first screen: nine crossings in 84px
          figures on deep sea green, the next sailing counting down
Scale     headline 120px on 16px body (7.5:1); 52px on phones; board figures 84px
          beside 13px port names
Colour    deep green #0B3B44 full-bleed for the first screen and the fares band;
          paper #EEF3F6 between; signal yellow only on "boarding"
Depth     route map drawn in SVG runs under the board and off the right edge; the
          board overlaps it; island photographs break the column in the delays section
Motion    entrance: ground, then board rows top to bottom 60ms apart, then headline
          and button (1.0s); scroll: the ferry travels its route line across two
          viewport heights as the map passes; pointer: a row lights its route
Still     board complete, every route drawn, ferry at its first port; all text visible
```

Showpiece, the launch page for a mechanical keyboard:

```text
Ambition  showpiece (product launch; the brief says "hoành tráng")
Moment    the keyboard seen from above at 1.4 times the viewport width, cropped by
          both edges, the product name set in 220px letters behind the key caps
Scale     220px name on 17px body (13:1); 64px on phones; 12px part numbers beside it
Colour    graphite #1B1D20 for the first three screens, turning to the case colour
          #D9482B for the "inside" chapter, then paper for specs and ordering
Depth     four planes: name, case, key caps, cable crossing into the next section;
          on scroll the board separates into plate, switches and caps
Motion    entrance: name, then the board slides up under it, caps settle row by row
          (1.2s); scroll: exploded view scrubbed across three viewport heights, each
          layer labelled as it parts; second piece: a key pressed in section view,
          driven by the pointer or a tap; sections hand off through the cable
Still     the exploded view as one composed drawing with all labels; the section
          view at mid-press; ordering form unaffected
```

## 8. Checking it

At the critique (see `critique.md`):

- Capture the page at several scroll positions, not only the top: the first screen, mid-sequence, each set piece, the calm sections, the footer. Capture again with reduced motion.
- Lay the frames side by side and ask which single one a visitor would remember tomorrow. If none stands out, the page is not done, whatever else passes.
- Check each budget line against the frames with the plan's own numbers: is the display type really at the stated size, does the ground really commit, are there three planes, did the sequence run?
- Put a competitor's name on the signature frame. If it still works, the moment came from an effect and not the subject.
- Then run the tells scan as usual. A page can be loud and generic at once.
