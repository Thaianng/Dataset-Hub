# UI craft

A designed interface is one where every large decision can be traced to its subject: the palette, the typefaces, the layout and the words belong to this product and would look wrong on another. The usual failure is the opposite of a mistake. Each choice is reasonable and each is the one a model reaches for on any brief, so the page arrives as cream paper with a serif and a clay accent, or a dark screen with a neon edge, or a grid of identical rounded cards under a tracked uppercase label. Nothing is broken and nothing was decided. The second failure is the over-correction: every default removed and nothing put in its place, so a landing page arrives pale, flat and still, and nobody remembers it.

This skill makes the decisions explicit before code exists, sets how much the page should dare, holds a floor that applies to every output, and checks the result with screenshots instead of from memory.

## Workflow

### 1. Name the kind of surface and set the ambition

The kind of surface changes almost every rule that follows, so settle it first, from the screen requested and not from the product.

| Kind | The visitor is | What good looks like |
| --- | --- | --- |
| Marketing page | deciding whether to act | one idea per screen, set large; the real thing shown; a point of view |
| Product UI (dashboard, tool, settings, admin) | doing a task | familiar controls, density, every state drawn; the tool disappears |
| Reading page (docs, article, book, changelog) | trying to understand | a calm column at a real measure, wayfinding, a frame with character |

A tool's landing page is a marketing page. A fashion brand's help centre is a reading page. Read `references/page-types.md` once the kind is known; it holds the differences and, for marketing pages, what each kind of business is built around.

Then set the ambition. It decides how loud the page is allowed to be, and the kind of surface gives the default.

| Ambition | Default for | The page |
| --- | --- | --- |
| Quiet | tools, dashboards, admin, docs, forms | steps back: restrained colour, modest type, motion only as feedback |
| Expressive | marketing and landing pages, portfolios, launch and event pages, deck covers | stages one strong statement: one oversize element on a calm, wide canvas, a ground that commits, overlap for depth, choreographed motion |
| Showpiece | a brand or product launch, or a brief that says "wow", "stunning", "cinematic", "ấn tượng", "hoành tráng", "nổi bật" | pushes all of that: a set piece owns the first screens, colour owns most of the page, motion runs as one performance |

A landing page must not come out quiet unless the brief asks for quiet ("minimal", "tối giản"). Inside an expressive page, forms, pricing and long text stay calm. `references/ambition.md` has the rules for choosing and the thresholds for each level; read it for every expressive or showpiece page.

### 2. Read the project before asking anything

Look for, in this order: a `DESIGN.md` or `design.md` (a locked system: follow it and skip to step 4); token files and `:root` blocks; the Tailwind config or `@theme`; font links; `package.json` (framework, component and icon libraries, motion libraries); two or three existing screens; and the product itself (a running dev server, a URL, screenshots in the repo). State in two or three lines what exists and will be kept, with file paths.

An existing coherent look is inherited, even with no `DESIGN.md`. Adding a section or component to an existing surface never restarts the design. A new identity is only on the table when the user asks for one or nothing exists yet.

### 3. Ask once

Send one message with at most four questions, and skip any the request already answers:

1. **Subject and material.** What is this, concretely, and what real material exists: screenshots or a running product, photographs, real numbers, named quotes, logos that may be used?
2. **Audience.** Who uses it, in what situation?
3. **Job.** The one thing the page should get someone to do or understand.
4. **Tone and ambition.** Ask for an extreme (austere, editorial, playful, technical, luxurious, brutal, soft). "Clean and modern" is not a tone, so ask what it should not look like instead. State the ambition you intend (quiet, expressive, showpiece) so the user can move it with one word.

If the user says to go ahead, or nobody can answer (a batch run), infer the answers and state them in one line at the top of the reply. Preferences may be inferred. Facts may not: a number, quote, customer name, logo or price that was not supplied does not appear on the page. A missing fact is left out or shown as an obvious blank to fill, and listed in the handover.

### 4. Write the design plan

Before any code, write a short plan in the reply: about 25 lines for a quiet surface, up to 35 with the wow budget.

- **Ambition.** The level and why (asked, or inferred from the kind of page).
- **Idea.** The one thing a visitor would describe an hour later. It should be the subject's strongest real thing shown at its best (the product doing its job, the photograph that is the place, a price set huge because it is the offer), not a mood.
- **Theme, when one fits.** With no existing system and no look pinned by the brief, shortlist from the fifty ready themes: `node scripts/theme-pick.mjs "<subject in English nouns>"`, look at the top two or three pictures, read exactly one theme file, and write `Theme <slug> (dials: ...)`. Its tokens and faces then fill the Palette and Type lines below. `references/themes.md` has the rules, including the font swaps thirty-one themes need for Vietnamese. When no theme suits the subject, compose the two lines yourself.
- **Palette.** Four to six named hex values with roles (ground, surface, ink, muted ink, accent, one more if needed), plus how much of the screen the accent covers. Choose light or dark from the scene of use (who, where, under what light), not from the category.
- **Type.** A pairing chosen from `references/type-library.md` (eighteen pairings with Google Fonts links and settings; `assets/type-specimen.html` shows them all), each face's role, the display weight, the body size, and the `h1` size at 1440px and 390px. One family or two; a third only for a single job such as code. For Vietnamese or any language beyond basic Latin, confirm coverage with `node scripts/font-coverage.mjs "<Family>"` before committing to a face.
- **Layout.** One sentence and a small ASCII wireframe of the first screen, with alignment stated (left, centred, split), and for a page the composition of each section by name from `references/compositions.md` (stage-split, ledge, overlap-panel, index-rows and so on), no two neighbours alike. For a product UI, the shell: navigation model, work areas, what the eye lands on first.
- **Sections or states.** For a page, the sections in order, each with its content and form. For a product UI, the states of each data region (loading, empty, error, full).

For expressive and showpiece, add the **wow budget**: six lines, each specific to this subject. A line that would read the same for a competitor is not filled in yet.

- **Moment.** One sentence: the frame a visitor would screenshot. What is in it, at what size, on what ground.
- **Scale.** Name the one oversize element (a word, a figure, a price, the product itself, the name in the footer) and its size: 9rem or more, or fitted to the container. Everything else stays in the ordinary scale: `h1` 72 to 96px at 1440px and 38 to 44px at 390px, display weight 300 to 600. A page where every heading is huge and heavy is loud, not impressive.
- **Colour.** The ground that commits: at least one full-bleed, screen-tall region on a dark, saturated or photographic ground, echoed once lower down. A grey-white page with one small accent does not qualify. Around it the page stays on one paper with two inks and one accent.
- **Depth.** The planes and how they overlap: at least three in the signature frame, made of real imagery or SVG art drawn for this subject, not flat boxes in a grid.
- **Motion.** Three things. A choreographed entrance for the first screen: headline lines rising from a mask, then the lead, then the actions, finished within 1.6 seconds. One scroll-driven sequence tied to the subject: a pinned stage (a tall section holding a `position: sticky` screen, 1.5 to 5 viewport heights of scroll) that shows a different picture at its start, its middle and its end, all derived from one scroll-progress variable. A pointer response on the signature object. Open `motion-craft/references/showpiece.md` before writing any of this, even if the patterns feel familiar: it holds the scroll model and run-tested recipes, and a page built from memory comes out as fade-ups on every section. A page with reveals but no sequence has not met this line.
- **Still.** What the page shows with reduced motion and with JavaScript off: every sequence resting in its best frame, nothing hidden.

```
Ambition expressive (public landing page; inferred)
Idea     the timetable is the hero: tomorrow's crossings, live, at display size
Palette  deep #0B3B44  paper #EEF3F6  surface #FBFDFE  ink #14202B  muted #51606C
         signal #F2B33D (only "boarding" and the primary button on deep)
Type     Commissioner 500 for heads (h1 84px at 1440, 40px at 390, -0.03em),
         400 for text (16/1.6); JetBrains Mono for times in columns only
Layout   left-aligned; head on columns 1-5, board on 5-12, overlapping the map
         +----------------------+---------------------------+
         | Ferry times for      | 06:40  Cu Lao Cham   112  |
         | the whole coast      | 07:15  Ly Son         38  |
         | [Find a crossing]    | 09:00  Phu Quy    cancel  |
         +----------------------+---------------------------+
Sections board hero (stage-split), route map (overlap-panel), delays by
         island (index-rows), fares (figure-rows), close (mast, name small)
Moment   the departure board fills the first screen in 84px figures on deep
         green, the next sailing counting down
Scale    the oversize element is the next sailing's time, 15rem on the
         board; headline stays at 84px, everything else 16 to 20px
Colour   deep green full-bleed for the first screen and the fares band
Depth    SVG route map under the board and off the right edge; board overlaps it
Motion   entrance: ground, board rows 60ms apart, headline, button (1.0s);
         scroll: the ferry travels its route as the map passes; pointer: a row
         lights its route
Still    board complete, routes drawn, ferry at its first port
```

**Then test the plan.** Ask of each line: would this have been produced for any similar brief? Run a neighbouring brief in your head (a different ferry company, a bus operator) and see whether the same palette, faces and layout fall out. Put a competitor's name on the page: if it still works, the plan is generic. Check the plan against the tells table below. Revise every line that fails and say in one sentence what changed and why. If the brief pins a look, follow it exactly, including when it asks for one of the tells: the tells are defaults to avoid when a choice is free, not prohibitions on what a user asked for.

Spend boldness on one thing and spend it fully. On a quiet surface that is a single exact detail. On an expressive page it is the signature moment, with scale, colour, depth and motion all working for it, and calm sections around it so it has something to stand against. Wow comes from the subject shown at a scale the visitor did not expect; an effect that could be pasted onto a competitor's page (a gradient mesh, glass cards, glow, particles) buys none and is still a tell.

**Composure is what makes the loud thing land.** The template sets and galleries this kit was built from get their impact from type and grid far more than from effects: two thirds of their pages do not move at all. Hold these numbers on every expressive and showpiece page; `references/compositions.md` and `references/type-library.md` have the full set and working CSS.

| | At 1440px | At 390px |
| --- | --- | --- |
| Container and gutter | 80 to 90rem, 64px gutters, 12 columns, 32px gap | 20px gutters, one column |
| Between sections | 120 to 176px | 80 to 96px |
| `h1` | 72 to 96px, weight 300 to 600, tracking -0.02 to -0.04em, line-height 1.02 to 1.1 (1.1 or more for Vietnamese) | 38 to 44px |
| `h2`, `h3`, lead, body, label | 44 to 56, 24 to 28, 18 to 20, 16 to 17, 13 to 14px | 30 to 34, 22 to 24, 17 to 18, 16, 13px |
| The one oversize element | 9 to 26rem, line-height 0.8 to 0.95, tracking -0.04 to -0.05em | fitted to the width |

- At most four sizes on a screen, each at least 1.3 times the next. Weight 700 and up only on condensed poster faces.
- Two inks and one accent; the lead and labels in the muted ink; the accent under a tenth of any screen.
- One left edge shared by the navigation, every heading and the footer; right-hand blocks start on column 7 or 8. Section heads split: heading on columns 1 to 7, one line on 9 to 12.
- Rules and space before boxes; depth from overlap (a panel across the edge of a field, a picture off the side), never from glow or glass.
- Buttons are small and calm (44px tall, 15px text, one pill or one square style); the headline does the shouting.

### 5. Build

1. **Tokens first.** Put every colour, font, size and space in custom properties before writing a component. Use the project's token names if it has them; otherwise take the starter from `design-tokens`. For a whole-page starting file, see `page-templates`.
2. **First screen before the rest.** Build the navigation and first screen, look at it at 1440 and 390, and fix it before building below. A wrong first screen means the plan is wrong, and it is cheaper to learn that now.
3. **Real content throughout.** Use the brief's nouns, numbers and names. Sample data inside a product mock must read as sample data (example.com, round amounts) and never as a claim.
4. **Every state.** Interactive elements get default, hover, focus-visible, active, disabled, and where relevant loading, error and success. Data regions get loading, empty, error and full.
5. **Still state first, then motion.** On an expressive or showpiece page, compose the page as it rests (the reduced-motion and no-script state) before adding the entrance, the scroll sequence and the pointer response, so movement enhances a finished composition and never hides an empty one.
6. **Watch selector specificity.** A section rule and an element rule silently cancel each other's padding more often than any other CSS fault here. The outer section owns background and block padding; the inner container owns width and inline padding only.

Read the reference for whatever the build leans on: `references/type-library.md` and `references/compositions.md` for any marketing page (pairings, sizes, the canvas and section skeletons to copy), `references/typography.md` when setting type in depth, `references/colour.md` when building the palette, `references/layout.md` for grids, spacing, hero and section composition, `references/components.md` for controls, forms, tables, navigation and states, `references/imagery-and-icons.md` whenever the page shows pictures, product screens or icons, and `references/copy.md` before writing any words that will ship.

### 6. Critique with screenshots

Do not hand over on the strength of having written the code. Capture the page at 1440x900, 390x844 and one middle width, in both colour modes if it has two, and look at the images. `references/critique.md` has the capture commands, the order of checks, and the scoring. The short version:

- Squint at each screenshot: with the words blurred, is there one clear first thing, and a rhythm of heavy and light?
- Walk the floor below, item by item, against the rendered page.
- Scan for every tell in the table below and in `references/tells.md`.
- Remove one thing. There is nearly always a decoration that does no work.
- For expressive and showpiece: capture at several scroll positions (first screen, mid-sequence, each set piece, a calm section) and once with reduced motion. Ask which single frame someone would remember tomorrow. If none, the page is not done.

Fix what one look shows in a single batch, then capture again. Two rounds is normal; a third means the plan needs changing, not the pixels. If no browser is available, say so plainly in the handover and list what was not seen.

### 7. Hand over

Report in a few lines: the idea, what was inferred, every blank the user must fill (missing facts, stand-in images with their sizes), what was checked in screenshots and at which widths, and the one piece of real material that would most improve the page. If the system should persist across sessions, offer to lock it in a `DESIGN.md` (see `design-tokens`).

## The floor

These hold for every output, whatever the brief and however small the change. They are not style; each one prevents a defect.

1. **Tokens for all colour and type.** No colour literal and no `font-family` outside the token block, so a theme change is one edit and drift is detectable.
2. **Visible keyboard focus.** Every interactive element has a `:focus-visible` style with at least 3:1 contrast that appears instantly. Never remove an outline without replacing it.
3. **Reduced motion respected, content visible without scripts.** Every animation has a `prefers-reduced-motion: reduce` fallback, and nothing is hidden at rest waiting for JavaScript to reveal it.
4. **No horizontal scroll from 320px to 1920px.** `overflow-x: clip` on `html` and `body` (not `hidden`, which breaks sticky), `width: 100%` instead of `100vw`, `minmax(0, 1fr)` on grid tracks that hold images or long words, `min-width: 0` on flex children that must shrink.
5. **Contrast.** Body text 4.5:1 (aim for 7:1), large text and meaningful icons 3:1, input borders and focus rings 3:1. Compute it; do not judge it by eye.
6. **Nothing invented.** No made-up metrics, testimonials, customer logos, awards, case-study counts or team members, and no form that prints "Sent" with no request behind it.
7. **Body text at 16px or more**, line-height 1.5 to 1.7, lines of 45 to 75 characters.
8. **A capped, centred container.** Past about 1440px the gutters grow; the measure and the column count do not.
9. **The first screen works at 1280x800.** On a marketing page the headline, one sentence and the primary action are visible without scrolling. Size heroes in `dvh` or `svh`, never `vh`.
10. **Touch targets of 44px**, with at least 8px between them; inputs at 16px font size on phones so the page does not zoom.
11. **Real icons.** One icon set at one stroke weight. Never an emoji or a Unicode glyph standing in for an icon.
12. **Semantic markup.** One `h1`, heading levels in order, `button` for actions and `a` for navigation, a `label` for every field, `alt` on every image (empty when decorative), `lang` on `html`, a real `title`.
13. **Colour is never the only signal.** Errors, states and chart series also carry text, an icon or a shape.
14. **Images have dimensions.** `width` and `height` (or `aspect-ratio`) on every image, lazy loading below the fold and never on the largest above it.
15. **No `transition: all`**, and no animating `width`, `height`, `top` or `left`. List the properties; move things with `transform` and `opacity`.
16. **One of each.** One primary button style, one container width, one radius per nesting level, one icon set, one link style.

## The tells that matter most

A tell is a default that appears whatever the subject. One proves little; a cluster is unmistakable. The full catalogue with fixes, including the tells of product UI, is in `references/tells.md`; read it before the plan test in step 4 and again at the critique.

| Tell | Do instead |
| --- | --- |
| Purple-to-blue (or purple-to-pink) gradient, on a hero, a button or text | One anchor hue as solid ink, chosen from the subject |
| Cream paper, high-contrast serif, terracotta accent | Move at least one axis: the accent first, then the ground, then the face |
| Near-black ground with one acid-green, cyan or vermilion accent and glowing edges | Pick dark only if the scene of use is dark; tint the ground; elevation by lightness |
| Content cut into identical rounded cards, same radius and soft grey shadow on each | Group by proximity and rules first; cards only for independent, clickable things; vary size by importance |
| Three equal columns of icon, heading, two lines | Show the feature working, or a list with facts; different widths for different weights |
| Tracked uppercase eyebrow above every heading | Delete it and let the heading carry the subject; labels in sentence case, untracked |
| One italic or coloured word inside a headline | One weight, one style, one colour; stress by line break or a second line at another size |
| Middle-dot meta strings (A · B · C), arrows glued to link text, coloured status dots | Line breaks, columns or hairlines; a verb as the label; a dot only for live state |
| Emoji as icons | One real icon set, or no icon |
| Inter, Roboto or the system sans as the display voice | A display face chosen for the subject, with a workhorse body face |
| Monospace on labels and captions to look technical | Mono only for code, figures in columns and measurements |
| The hero metric: big number, small label, row of supporting stats | Numbers only if supplied, each in the sentence it proves |
| Hero, three features, call to action, four-column footer | Build from what this kind of business actually shows (menu, timetable, catalogue, the product at work) |
| Numbered markers 01 / 02 / 03 on things that are not a sequence | A real ordered list when order matters; otherwise no numbers |
| Fade-and-rise on every section, lift on every card | Choreography written for this page (one entrance, one sequence); on a quiet surface, only motion that answers an action |
| Drawn browser chrome, floating blurred orbs, decorative grid backgrounds | A real screenshot in a plain frame; a solid or photographic ground |

Avoiding a tell by swapping in its nearest neighbour (teal gradient for purple, a pill label for an eyebrow) is the same default with a different colour. Replace the decision, not the surface.

## Reference files

| File | Read when |
| --- | --- |
| `references/page-types.md` | step 1, as soon as the kind of surface is known |
| `references/ambition.md` | setting the level; writing the wow budget for any expressive or showpiece page |
| `references/tells.md` | before testing the plan, and at the critique |
| `references/themes.md` | starting a page with no existing look: how to pick and apply one of fifty ready themes (palette, faces, surfaces, controls, motion), with the Vietnamese font swaps |
| `references/themes/<slug>.md` and `.jpg` | the one theme chosen; read one file only, and its picture for the material, never the layout |
| `scripts/theme-pick.mjs` | to shortlist themes for a subject, or `--list` them all |
| `references/type-library.md` | choosing a pairing: eighteen tested pairings with links, weights, tracking and leading, all covering Vietnamese; the numbers for a calm scale |
| `assets/type-specimen.html` | to see the pairings on a real headline; open with `?only=<id>` |
| `scripts/font-coverage.mjs` | before using any face for Vietnamese or another non-English language |
| `references/compositions.md` | laying out any page: the canvas numbers and twelve section skeletons as CSS |
| `assets/compositions.html` | the twelve skeletons built and run at five widths; copy from it |
| `references/typography.md` | setting a scale in depth, any text-heavy screen, Vietnamese text |
| `references/colour.md` | building a palette, dark mode, any contrast question |
| `references/layout.md` | grids, spacing rhythm, hero, section composition, responsive behaviour |
| `references/components.md` | buttons, forms, cards, tables, navigation, dialogs, empty, loading and error states |
| `references/imagery-and-icons.md` | photographs, product screenshots, illustrations, icons, logos, charts |
| `references/copy.md` | before writing headlines, buttons, errors or any text that ships |
| `references/critique.md` | step 6, before handing over |

Sibling skills: `design-tokens` for the token file, themes and `DESIGN.md`; `motion-craft` for anything that moves; `page-templates` for starting files; `ui-audit` to review a UI that already exists; `react-patterns` for component implementation; `plain-writing` for longer prose.

## Done when

- The plan was written, tested against "any brief", and the revision (or the reason none was needed) was stated.
- Every floor item was checked against the rendered page, with contrast computed for the text pairs.
- Screenshots at desktop and phone widths were looked at, and what they showed was fixed.
- No tell from the table remains unless the brief asked for it, and that exception was said out loud.
- The ambition was stated; on an expressive or showpiece page every wow budget line is visible in the screenshots, one frame is memorable, and the still state is complete.
- The page is composed: one oversize element, display weight 600 or under, at most four sizes on a screen, one shared left edge, no two neighbouring sections on the same skeleton.
- Every data region and control has its states; every picture and number is real or marked as a blank.
- The handover lists inferences, blanks, and what was and was not verified.
