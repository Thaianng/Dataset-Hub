# Scoring rubric

Contents

1. How to score
2. The eight dimensions, with checks and score anchors
3. Generated-UI tells
4. Copy tells
5. Cognitive load check
6. Usability heuristics (for product flows)
7. Persona walks
8. Score bands

## 1. How to score

Score each dimension 0 to 4. Give one reason and one screenshot per score; a number without evidence is an opinion.

| Score | Meaning |
| --- | --- |
| 0 | Broken: the dimension actively prevents use |
| 1 | Major problems on most of the surface |
| 2 | Works, with clear gaps a user would notice |
| 3 | Good, with small isolated issues |
| 4 | Deliberate throughout; nothing to add |

A 4 is rare. Score against the product's purpose: a dense internal tool is not penalised for lacking a hero, and a marketing page is not penalised for lacking bulk actions. Mark a dimension "n/a" instead of forcing a number, and read the total as a percentage.

Look before you lint. Form the visual judgment from the screenshots first; use script output to confirm or locate, never to decide.

## 2. The eight dimensions

### Hierarchy

Checks:

- Squint test: blur or shrink the screenshot. The most important element should still be the most prominent, and the eye should have an obvious first, second and third stop.
- One primary action per view. Two filled buttons side by side means nothing is primary.
- The first screen at 1280 by 800 shows what this is, the key supporting line and the main action without scrolling.
- Importance is carried by size, weight, position and space, not by colour alone or by boxing everything.
- No more than about four visible choices at any decision point; the rest is grouped or disclosed on demand.
- Headings sit closer to what they introduce than to what precedes them (space above at least about twice the space below).

Anchors: 1 means everything has the same weight or several things shout at once. 2 means a second look is needed to find the main action. 3 means it survives the squint test with one or two competing elements. 4 means the reading order is unmistakable at every width.

### Typography

Checks:

- At most two or three families; a small set of sizes with visible steps (adjacent sizes that differ by 1 or 2px read as mistakes).
- Body text 16px or more on phones; nothing functional under 12px; multi-line text leaded 1.4 to 1.7, headings tighter (1.0 to 1.25).
- Line length 45 to 75 characters for running text.
- Same role, same style: all card titles match, all captions match.
- Uppercase headings that can wrap have line-height of at least 1.0; long uppercase labels and wide letter-spacing on small text are hard to read.
- Numbers that update or sit in columns use tabular numerals.
- Tall scripts and stacked diacritics (Vietnamese, Thai) are not clipped by tight line-height with `overflow: hidden`.
- Fonts load without a jump: `font-display` set, fallback of similar width.
- No faux bold or italic (a weight or style the loaded font files do not contain).

Anchors: 1 means sizes and weights appear arbitrary. 2 means a scale exists but is broken in places or the measure is too wide. 3 means consistent with a few stray values. 4 means every text style is a named role used consistently.

### Colour and contrast

Checks:

- Computed contrast for the real pairs (see `accessibility.md` for thresholds), in both themes, including muted text, placeholders, disabled states, text on coloured fills and text over images.
- Colour meanings are stable: one red means error everywhere; the accent marks interactive or important things and covers only a small part of any screen.
- Information is never carried by colour alone (status has an icon or word, links in text are underlined or otherwise marked).
- Greys belong to one family; no stray near-duplicates (#333, #343434, #2f2f2f).
- Dark mode is a designed theme, not an inversion: surfaces get lighter as they rise, shadows are replaced by lightness, saturated colours are toned down, logos and transparent images still show.
- No colour literals outside the token source.

Anchors: 1 means failing contrast on primary content or colour used at random. 2 means main text passes but secondary text, states or dark mode fail. 3 means all pairs pass with a few hard-coded strays. 4 means every colour is a token with a consistent meaning in both themes.

### Spacing and alignment

Checks:

- Spacing values come from a scale (for example 4, 8, 12, 16, 24, 32, 48, 64). Count the distinct values in use; many one-off values is the finding.
- Proximity shows grouping: related items are closer to each other than to unrelated ones. Equal spacing everywhere flattens structure.
- Edges align to a small number of vertical lines; text baselines in a row align; icons are optically centred with their labels.
- Padding inside a box is at least half the text size from the sides and never lets text touch an edge; phone gutters are 16px or more.
- Section rhythm varies with importance instead of the same gap at every seam.
- Controls in one row share a height; an input matches the button beside it.
- Containers have a maximum width; nothing stretches edge to edge on a wide monitor without intent.
- No card inside a card; one level of containment per group.

Anchors: 1 means crowding, collisions or arbitrary gaps. 2 means generally ordered with visible misalignments. 3 means on a scale with a few optical issues. 4 means consistent rhythm and alignment at every width.

### Consistency

Checks:

- The same component is used for the same job; no second button recipe, second modal style, second icon family.
- Same radius, border weight, shadow language and icon stroke across the surface.
- The same action has the same label, position and behaviour everywhere ("Save" is not "Submit" on the next screen).
- Patterns match neighbouring screens in the product: where filters live, how tables paginate, whether saves are explicit or automatic.
- Tokens are used rather than re-typed values.

Anchors: 1 means each screen looks like a different product. 2 means a system exists and is often bypassed. 3 means a few one-offs. 4 means a newcomer could predict any unseen screen.

### States

Every interactive element needs the states that apply to it. A control missing one is unfinished.

| State | Expectation |
| --- | --- |
| Default | Looks interactive without hovering |
| Hover | One signal (tone, border or 1 to 2px lift), pointer devices only |
| Focus | A ring at 3:1 or better against its surroundings, shown instantly, never clipped |
| Active | Visible press feedback |
| Disabled | More than opacity alone: native `disabled` or `aria-disabled`, a not-allowed cursor, and a reason nearby when the user will wonder why |
| Loading | Inline progress; the label stays readable and the control does not change width; double submission is prevented |
| Error | Message next to the cause, in words, with what to do; not colour alone; input preserved |
| Success | The result itself is the confirmation; a toast only when the effect is not visible |

Screen-level states: first-use empty, no results, loading (skeleton shaped like the content), partial data, error with retry, offline, no permission. An empty state names what is empty, why it matters and offers one action.

Anchors: 1 means only the happy path exists. 2 means some states exist, error or empty are missing. 3 means all major states exist with rough edges. 4 means every state is designed, including partial and permission-limited ones.

### Copy

Checks:

- Labels name the outcome with a verb and object ("Delete project", not "OK" or "Submit").
- An error says what failed, why if known, and what to do next; no raw codes or stack text as the message.
- The same thing has the same name everywhere; capitalisation and punctuation are consistent.
- Each idea is said once. A subheading that restates the heading, or helper text that restates the label, goes.
- Destructive confirmations name the object and the consequence, and the button repeats the action.
- Placeholders are examples, never labels or instructions.
- Loading text names the real operation; progress is never invented.
- Headline test for marketing surfaces: would the line pass unchanged on a competitor's page? If yes, it says nothing.
- No leftover scaffolding: lorem ipsum, "Jane Doe", "[Company Name]", template braces, markdown symbols rendered on the page.

Anchors: 1 means jargon, placeholders or misleading labels. 2 means understandable but generic or inconsistent. 3 means clear with a few vague strings. 4 means specific, consistent, and useful under stress.

Rewriting copy at length belongs to `plain-writing`; here, flag and propose the fix for each string.

### Generated-UI tells

Section 3 lists them. Score by how many appear and how prominent they are: 1 means the page is assembled from them, 2 means several including one in the first screen, 3 means one or two minor ones, 4 means none, and the screen could not be mistaken for another product's.

## 3. Generated-UI tells

One tell proves little; clusters are the signal. Each has a fix that stays inside the existing system.

Colour and surface

- Purple-to-blue or purple-to-pink gradients, gradient text, glowing blurred blobs behind content. Fix: one anchor hue, solid colours.
- A framework's default palette used as the brand (stock indigo, violet, slate). Fix: the project's own colours as tokens.
- Pure black on pure white with zero-chroma greys beside a coloured accent. Fix: tint neutrals slightly toward the brand hue.
- A coloured glow as a shadow on dark backgrounds.

Type

- The display face is a default sans, with mono used as costume on labels and captions that are not code.
- Small uppercase letter-spaced labels everywhere, especially a short "eyebrow" label above each heading announcing it. Fix: remove; let the heading do the work.
- One word of a heading set in italic or in the accent colour for emphasis.

Structure

- The stock page: centred hero, three equal icon-above-heading cards, a call-to-action band, a four-column footer.
- Every card identical: same padding, same icon tile, same lift on hover. A thick coloured stripe down one side of a card.
- Everything centred on one axis; a pill or badge above the headline; two filled buttons side by side.
- Each section separated the same way with the same gap; sections that are a heading and one line adrift in empty space.
- A box with nothing in it but a gradient where a picture belongs; a drawn illustration or hand-built fake browser or phone frame where a real screenshot belongs.
- A row of statistics under the hero.

Chrome and content

- Invented metrics, testimonials, logos or customer counts. This is a defect, not a tell: report as P1 and replace with real material or remove.
- A form or button that reports success with no request behind it. Also a defect.
- Emoji used as icons; two icon families mixed.
- Meta strings joined with middle dots, an arrow glued to every link label, decorative status dots.
- Rotated decorative text, "scroll" cues, version badges in the hero.

Motion

- The same fade-up on every section as it scrolls into view; the same lift or scale on every card; bounce on ordinary state changes; a toast celebrating something already visible. Motion findings in depth belong to `motion-craft`.

## 4. Copy tells

Words that stand in for a missing fact: seamless, effortless, robust, powerful, cutting-edge, revolutionary, next-generation, world-class, best-in-class, game-changing, elevate, unlock, unleash, empower, supercharge, leverage, reimagine, delve, tapestry, landscape, journey, ecosystem. Each replaces something concrete: "seamless" for the actual setup steps, "robust" for what happens on failure, "powerful" for the number. A word that is literal for the trade stays.

Stock lines: "In today's fast-paced world", "Unlock the power of", "Say goodbye to", "Whether you're A or B", "Join thousands of", "Trusted by teams worldwide", "Ready to transform your X?", "X made simple", "in just a few clicks", "It's not just X, it's Y".

Shapes that survive review because they look like good copy:

- Invented specifics used as decoration ("38% fewer re-runs", "Batch No. 047"). If the detail is not from the client, it goes.
- Two-fragment headings ("Twelve rooms. Three ways to stay.") more than once a page.
- Contrast frames ("not X but Y", "rather than", "instead of") and runs of negation ("No forms, no waiting") used repeatedly.
- A trailing "-ing" clause added to a fact (", ensuring a smooth start"); a question answered at once ("The result? ...").
- The same warm, wry, slightly literary voice regardless of the client.
- A section's last line restating its heading; one fact (a price, a date) printed in four places.

The fix is never a synonym. Replace the phrase with the specific fact it was covering for, or delete it.

## 5. Cognitive load check

Count the failures.

- Single focus: the primary task can be completed without competing elements.
- Chunking: information comes in groups of four or fewer.
- Grouping: related items are visibly grouped.
- Hierarchy: the most important thing is obvious at once.
- One decision at a time.
- Few choices: four or fewer visible options at each decision point (five to seven is the edge; eight or more gets skipped or abandoned).
- No memory bridge: nothing from a previous screen must be remembered to act on this one.
- Progressive disclosure: complexity appears when needed.

0 or 1 failures is low load, 2 or 3 is moderate, 4 or more is a P1 finding in its own right. Practical limits: one primary and one or two secondary actions with the rest in a menu; five or fewer top-level navigation items.

## 6. Usability heuristics

For product flows, score these ten 0 to 4 as well and report the weakest three. Skip any that do not apply to the surface.

| Heuristic | Look for |
| --- | --- |
| Visibility of system status | Loading, saving, progress, current location, confirmation of every action |
| Match with the real world | The user's vocabulary, familiar icons, natural order |
| User control and freedom | Undo, cancel, back, clear filters, a way out of every multi-step flow |
| Consistency and standards | Same words and patterns; platform conventions followed |
| Error prevention | Constraints, sensible defaults, confirmation only for irreversible actions, autosave |
| Recognition over recall | Visible options, labels on icons, recent items, autocomplete |
| Flexibility and efficiency | Keyboard shortcuts, bulk actions, nothing forced on experts |
| Minimalist design | Only what this step needs; no decorative clutter |
| Error recovery | Plain-language errors next to the cause with a next step; input preserved |
| Help | Contextual hints where decisions happen, reachable without leaving the task |

Prefer undo to confirmation for reversible actions (act at once, offer Undo for 5 to 10 seconds). Keep confirmation for irreversible ones.

## 7. Persona walks

Pick two or three and walk the primary task as each. Report specific red flags, not general concerns.

| Persona | Behaviour | Red flags |
| --- | --- | --- |
| Hurried expert | Skips instructions, uses the keyboard, wants bulk actions | Forced tours, no shortcuts, slow unskippable animation, one-at-a-time workflows, redundant confirmations; cannot finish the core task in a minute |
| Confused first-timer | Reads everything, takes labels literally, fears mistakes | Icon-only navigation, unexplained terms, no clear first action within five seconds, no confirmation that an action worked, no way back |
| Keyboard and screen-reader user | Tabs linearly, navigates by headings, cannot see hover | Unfocusable controls, invisible focus, unlabeled buttons, hover-only actions, focus lost after a dialog closes |
| Phone user in a hurry | One thumb, bright sun, patchy network | Small or crowded targets, primary action out of thumb reach, long forms without the right keyboard, no offline or retry path |
| Low-vision user | 200 percent zoom, high contrast | Clipped text, two-way scrolling, pale secondary text, information by colour alone |

## 8. Score bands

Design rubric, eight dimensions, 32 points: 29 or more is excellent (polish only); 23 to 28 good (fix the weak dimensions); 16 to 22 acceptable (significant work before users are happy); 10 to 15 poor (the core experience is compromised); below 10 means the surface needs redesign, which is a `ui-craft` job, and the audit should say so plainly rather than list a hundred findings.

With dimensions marked n/a, use the percentage: 90 excellent, 70 good, 50 acceptable, 30 poor.

The score is a summary for tracking change between audits. The ranked findings are the deliverable.
