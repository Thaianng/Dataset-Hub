# UI audit

A good audit is a short ranked list of things a real user will hit, each with proof, a location and a fix that fits the existing system. It usually goes wrong in three ways: opinions with no evidence ("the hierarchy could be stronger"), a long flat list where a blocked keyboard user sits next to a 2px misalignment, and a "polish pass" that quietly turns into a redesign. A fourth, quieter failure is testing only the demo data the design was built around.

Report first, fix second. Some findings are decisions (truncate or wrap, paginate or virtualise) that belong to the user.

## Reference files

- `references/rubric.md`: the scored design rubric (hierarchy, typography, colour, spacing, consistency, states, copy, generated-UI tells) with what each score means, plus usability heuristics and persona walks. Read it at step 3.
- `references/accessibility.md`: the full WCAG 2.2 AA checklist with thresholds, the keyboard walk, widget keyboard contracts and code fixes. Read it at step 4.
- `references/stress-tests.md`: the catalogue of realistic worst-case values, the failure-signature table (what you see, cause, fix) and the capture snippet. Read it at steps 1 and 5.
- `scripts/contrast.mjs`: WCAG contrast for colour pairs, with a nearest-passing suggestion.
- `scripts/ui-smells.mjs`: static sweep for `transition: all`, hard-coded colours, removed outlines, disabled zoom, `100vh`, clickable divs, images without alt or dimensions, missing reduced-motion handling and similar.

Both scripts are Node, dependency-free, and print leads to verify, not verdicts.

## Workflow

### 0. Scope and system

Before judging anything, establish what you are judging against.

- What is the surface for, who uses it, and what is the one primary action? A dense operations table and a marketing page are held to different standards.
- Which depth was asked for: audit only, polish (fix what is named, keep layout and system), or harden (make it survive real data)? Do not exceed it.
- Read the project's tokens, shared components and one or two neighbouring screens. That system, not your taste, is the reference for "consistent". If there is no formal system, infer the conventions from what repeats.
- List the states and routes in scope. If the app needs data or a login to reach them, ask or use fixtures; do not audit a login wall and call it done.

### 1. Capture

Screenshots are the evidence; every visual finding should point at one.

- Widths: 320, 375, 768, 1280, 1440, and 1920 if the layout is fluid. Capture the first screen and the full page.
- Both themes if a dark mode exists, and reduced motion once.
- Each state in scope: default, loading, empty, error, populated-to-overflowing.
- Use whatever browser automation the session has. Look before concluding there is none: a browser tool in the session, `playwright` or `puppeteer` in the project's dependencies, `npx playwright --version`, a `chromium`, `google-chrome` or `firefox` binary on the path. If the project already has Playwright, the snippet in `references/stress-tests.md` captures the whole matrix. If no browser is available, say so in the report with what you looked for, reason from source, and mark every visual finding as inferred. Do not install a browser just for the audit without asking.
- Wait for fonts and images before capturing, and look at the screenshots before reading the linter output, so the tools do not write your verdict.

### 2. Static sweep

```bash
node scripts/ui-smells.mjs src/ public/index.html
node scripts/contrast.mjs --suggest --file pairs.txt     # lines: fg | bg | label
```

Both scripts sit in this skill's `scripts/` directory, so call them by that path from the project root. For a handful of pairs pass them as arguments (`node contrast.mjs --suggest "#999" "#fff" "#fff" "#7fd1c7"`); for more, write `pairs.txt` in a temporary directory, not in the project and not in the skill folder.

Build the pairs from the text, border and state colours that actually sit on each surface, in both themes: body text, muted text, placeholder, link, disabled, button label on its fill, error text, focus ring against its neighbours. Confirm each static hit in the rendered page before it becomes a finding; a hard-coded colour inside a token file or an `outline: none` with a proper `:focus-visible` replacement is not a defect.

### 3. Walk the rubric

Score each dimension 0 to 4 using `references/rubric.md`, with a one-line reason and a screenshot reference. In brief:

| Dimension | The question |
| --- | --- |
| Hierarchy | With eyes half closed, is the most important thing the most prominent, and is there exactly one primary action per view? |
| Typography | A small set of sizes with clear steps, body at 16px with 1.5 leading and 45 to 75 characters a line, no text under 12px? |
| Colour and contrast | Do pairs pass, does colour carry meaning consistently, is the accent used sparingly, do both themes hold? |
| Spacing and alignment | Is spacing from a scale, are related things closer than unrelated things, do edges line up? |
| Consistency | Does the same thing look and behave the same everywhere, using shared components and tokens? |
| States | Does every control have default, hover, focus, active, disabled, loading, error and success where they apply? |
| Copy | Would each label, error and empty state make sense to a first-time user, and could the headline belong to any other product? |
| Generated-UI tells | Does it read as a template: stock gradient, three identical icon cards, a pill above the headline, invented metrics? |

Judge specificity first and by eye: could an unrelated product ship this screen unchanged? Then walk the primary task as two or three personas from the rubric (keyboard-only user, hurried expert, confused first-timer) and note where each gets stuck.

### 4. Accessibility

Work through `references/accessibility.md`. The parts that find the most real defects, in order:

1. Keyboard walk: unplug the mouse. Tab from the address bar through the primary task and back. Every control reachable, focus always visible, order matches the visual order, Escape closes overlays and focus returns to the trigger, no trap.
2. Contrast: 4.5:1 for text, 3:1 for large text (24px, or 18.66px bold), 3:1 for icons, input borders and focus rings. Never round a failing ratio up.
3. Names and semantics: every control has an accessible name, every input a visible label, one `h1`, headings in order, landmarks present, buttons are `<button>` and navigation is `<a href>`.
4. Target size: 24 by 24 CSS px is the AA minimum; aim for 44 by 44 on touch surfaces.
5. Zoom and reflow: 200 percent zoom and a 320px viewport with no clipped text or two-way scrolling.
6. Motion: `prefers-reduced-motion` gives a calmer version that still shows state changes; nothing flashes more than three times a second; anything that moves for more than 5 seconds can be paused.

Automated checkers catch roughly a third of issues. A clean automated run is not a pass.

### 5. Stress it

Demo data is chosen, without anyone noticing, to make the design look good. Undo that choice one field at a time using `references/stress-tests.md`.

- Map every value the screen renders (including counts, timestamps, badges, avatars and the list length itself) with its source and its real limit from the schema or API. "No limit found" is itself a finding.
- Build one worst-case dataset that is plausible, not random: a long hyphenated name, a 60-character email, a two-letter name, a missing avatar, a count of exactly 1, a count of 1,284,000, a German compound label, an unbroken Vietnamese string with stacked diacritics, a right-to-left name. Spread the failures across the first few rows.
- Inject it through the same boundary as the demo data (fixture, mock, props, API stub), never by editing markup. A dev-only switch such as `?data=worst` that persists in the URL makes it repeatable; add positions for empty, one item and 1,000 rows.
- Then change the environment: the component's real container width, 320px, 200 percent zoom, dark mode, `dir="rtl"`, slow 3G with CPU throttling, offline, a failed request, a double click on submit, back button mid-flow.
- Match what you see against the failure-signature table. Most overflow bugs are one of four causes: a flex child without `min-width: 0`, a fixed-size box without `flex-shrink: 0`, an unbreakable string without `overflow-wrap: anywhere`, or a fixed height on a box that holds text.

### 6. Responsive behaviour

- No horizontal scroll at any width from 320 to 1920. Usual causes: `100vw`, a fixed width, an unshrinkable flex child, a wide table or code block.
- Buttons and primary navigation labels never wrap; shorten the label, then `white-space: nowrap`, then collapse the row into a menu.
- Nothing is hover-only. Actions that appear on hover are unreachable on touch and by keyboard.
- Breakpoints follow the content, not device names; capability is detected with `(hover: hover)` and `(pointer: coarse)`, not width.
- Tables on a phone keep the identifying column and the action in view, by restacking rows or pinning the first column.
- Heights that meet mobile browser chrome use `dvh` or `svh`; fixed bars respect `env(safe-area-inset-*)`; inputs are at least 16px so iOS does not zoom on focus.
- At 1920 the content has a maximum width and does not strand on one side; lines do not run past 75 characters.

### 7. Performance basics

Measure if you can (Lighthouse, a DevTools trace); otherwise report source-level findings and label them "potential". Never state a metric you did not measure.

| Check | Target |
| --- | --- |
| Largest contentful paint | 2.5s or less; the LCP image is not lazy-loaded and has `fetchpriority="high"` |
| Cumulative layout shift | 0.1 or less; every image, video, embed and async slot reserves its space with `width` and `height` or `aspect-ratio` |
| Interaction to next paint | 200ms or less; no long tasks over 50ms in handlers |
| Images | Modern format, `srcset` and `sizes`, no source more than about 2x its displayed width, below-the-fold images `loading="lazy"` |
| Fonts | At most two families and four files, WOFF2, `font-display: swap` or `optional`, the main face preloaded, fallback metrics close enough not to shift |
| Scripts | Non-critical scripts deferred; scroll and resize listeners passive; no layout reads inside loops that write styles |

Deeper performance work belongs to `react-patterns` and `ship-safely`; animation jank belongs to `motion-craft`.

### 8. Report

Rank by what the user experiences, not by how easy the fix is.

| Severity | Meaning | Examples |
| --- | --- | --- |
| P0 blocking | A task cannot be completed, data is lost or wrong data is shown | Submit unreachable by keyboard, menu pushed off screen at 375, error wipes the form |
| P1 major | Serious difficulty, or a WCAG AA failure | Body text at 3.2:1, no focus indicator, no error state, layout breaks at 200 percent zoom |
| P2 minor | Annoying, with a workaround | Badge wraps, "1 members", layout shift on image load |
| P3 polish | Visible only on inspection | Optical misalignment, inconsistent radius, straight quotes |

Tie-breaker between two levels: would a user contact support about it? Then it is at least P1.

Each finding is one block:

```
[P1] Email overflows and hides the row menu
Where: MemberRow, src/components/MemberRow.tsx:41 (screenshot members-375-worst.png)
User experiences: at phone width the actions menu is off screen, so a member cannot be removed
Cause: the text column has no min-width: 0 and the address has no break opportunity
Fix: min-width: 0 on .member-text, overflow-wrap: anywhere on the email, flex-shrink: 0 on the menu button
Evidence: verified in browser at 375 and 320
```

Structure of the report:

1. Verdict in two or three sentences, with the rubric scores and counts per severity.
2. Defects: P0 to P2, worst first.
3. Polish: P3 items in a separate, short list. Keep it to the handful that matter; a long tail buries the real problems.
4. Patterns: recurring causes worth one systemic fix ("hard-coded greys in 14 components" is one finding, not 14).
5. Decisions for the user: findings with more than one right answer, each with your recommendation.
6. What held up: the worst cases the UI already survives, so nobody "fixes" them.
7. What was not checked, and which findings are inferred from code rather than seen.

Then stop and let the user choose what to fix, unless they asked for fixes in the same request.

### 9. Fix inside the existing system

Classify each drift before touching it, and fix at the narrowest correct level.

| Kind | Fix |
| --- | --- |
| Missing token | Add the value to the token source once, then use it (token design itself belongs to `design-tokens`) |
| One-off implementation | Replace it with the shared component or pattern that already exists |
| Local defect | Correct it in place |
| Conceptual mismatch | Stop and say so; a wrong concept is a redesign for `ui-craft`, not something to smuggle into a polish |

Rules while fixing:

- Order: blocked tasks and inaccessible paths, then missing states, then responsive and system drift, then visual inconsistencies, then cleanup.
- Keep content, wiring and identity. Do not rename props, drop ids, `name`, `href` or test hooks, move logic, change copy claims, or delete files as part of a visual fix. Tighten wording only where a finding names it, and list every changed line.
- Use existing tokens, components and conventions. Do not introduce a new colour, radius, shadow, spacing value or dependency to fix one screen.
- Fix the cause, not the symptom: `min-width: 0` on the flex child, not `overflow: hidden` on the parent that then clips focus rings.
- Do not add animation to make the polish visible.
- After each batch, re-capture the same matrix and flip through every data state, including the demo state: a fix for the worst case must not regress the normal one.
- Keep the worst-case fixture as a regression test; keep the toggle dev-only.

## Done when

- Screenshots exist for every width, theme and state in scope, or the report says exactly what could not be captured.
- Each rubric dimension has a score with a reason, and every finding has severity, location, user impact, fix and an evidence label (seen or inferred).
- The keyboard walk of the primary task was performed, and contrast was computed for the real colour pairs.
- A worst-case dataset, the empty state, the single-item state and the error state were rendered and looked at.
- Defects and polish are separated, and decisions are handed to the user rather than made silently.
- If fixes were applied: they use the project's existing tokens and components, the capture was repeated, and the before and after are shown for each fixed finding.
