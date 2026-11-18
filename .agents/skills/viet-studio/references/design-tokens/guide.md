# Design tokens

A token system is good when a change of mind costs one edit: a new accent, a tighter radius or a dark theme is made in one place and every screen follows, with contrast still passing. It goes wrong in two ways. Either there are no tokens and the same grey exists as eleven hex values, or there are hundreds of tokens named after their values (`--blue-500`, `--spacing-13`) that components reference directly, so nothing can be themed and nobody knows which one to use.

The cure is small: few tokens, named for their job, in layers, with the checks run rather than assumed.

## What is in this skill

| Path | What it is |
| --- | --- |
| `assets/tokens.css` | A commented three-layer starter with light and dark themes; contrast ratios stamped at the bottom |
| `assets/themes/*.css` | Eight ready themes that override the semantic layer: fjord, workbench, orchard, oxblood, night-shift, folio, marigold, lido |
| `assets/theme-preview.html` | A specimen page to look at `tokens.css` and any theme in a browser |
| `assets/DESIGN.md` | A template that records the system so a later session cannot drift from it |
| `scripts/contrast.mjs` | Computes WCAG ratios for every text pair in a token file (hex, rgb or OKLCH); can stamp them into the file |
| `scripts/find-drift.mjs` | Counts hard-coded colours, spacings, sizes, radii, shadows, z-indexes and durations outside the token file |

Both scripts need only Node 18 or later.

## Workflow

### 1. Detect before you build

In a project with existing screens the first move is to find out what is already there. Never add a second system beside one that exists.

1. Look for a declared system: a `DESIGN.md`; `:root` custom properties; `@theme` or `tailwind.config.*`; `tokens.*`, `theme.*`, `variables.*`; a component library's theme (shadcn/ui variables, MUI theme, a CSS-in-JS theme object).
2. Run the drift scan to see how much of the code bypasses it:

   ```bash
   node scripts/find-drift.mjs src --tokens src/styles/tokens.css
   ```

3. Decide which case this is:

| Found | Do |
| --- | --- |
| A system that is used | Extend it in its own names, format and scale. Audit drift against it, not against this skill's defaults |
| A system that is mostly bypassed | Keep its names, fix its gaps, then migrate usage (step 6) |
| No system, but repeated values | The repeated values are the input: derive the scales from the most frequent ones, snapped to a 4px grid |
| Nothing at all | Start from `assets/tokens.css` |

State the finding in two or three lines before changing anything.

### 2. Decide the inputs

A system needs only a handful of real decisions. Get them from the brand, from `ui-craft`'s design plan, or by asking once:

- the accent hue, and whether neutrals lean warm or cool;
- light, dark or both (from where the product is used, not from fashion);
- the display, text and mono typefaces, each of which must cover the languages the product ships in;
- density: marketing (open), application (compact), or reading;
- corner character: square, slight, soft or round.

If the user wants a ready look, offer two or three of the themes in `assets/themes/` that suit the subject and let them pick. Open `assets/theme-preview.html` to show them.

### 3. Build the three layers

Read `references/architecture.md` for the full rules. In short:

- **Primitives** are raw values: a neutral ramp, an accent ramp, state hues, font stacks. Nothing outside the token file may reference them.
- **Semantic tokens** say what a value is for: `--bg`, `--surface`, `--ink`, `--line`, `--accent`, `--accent-ink`, `--focus`, `--err`. Components use these. A theme changes only these.
- **Component tokens** exist only where a component must differ from the semantic default or be themed alone: `--button-height`, `--field-border`. A dozen is typical.

Name by purpose, never by value: `--ink-2`, not `--gray-700`; `--radius-m`, not `--radius-8`. A token named after its value has to be renamed the day the value changes.

The semantic names in `assets/tokens.css` are the kit's shared contract (the same names `page-templates` uses). Keep them unless the project already has its own.

Build colour with `references/colour-ramps.md` and the scales with `references/scales.md`. Use real values from those files; do not invent a scale per project.

### 4. Make light and dark properly

Dark is a second design of the same system: only semantic tokens move, hues stay put, surfaces get lighter as they rise, the accent gains lightness and loses chroma, and shadows give way to lighter surfaces and a hairline ring. The mechanism (OS preference by default, a `data-theme` attribute to pin either mode, no flash on load) and the derivation table are in `references/colour-ramps.md`. Do not ship a second mode nobody asked for; it doubles what must be verified.

### 5. Verify with numbers

Run the contrast check on the token file, in every mode, and fix failures at the token, not in a component:

```bash
node scripts/contrast.mjs src/styles/tokens.css           # exits 1 if any pair is under its minimum
node scripts/contrast.mjs src/styles/tokens.css --stamp   # also writes the ratios into the file as a comment
node scripts/contrast.mjs --pair "#5b6470" "oklch(97% 0.008 235)"   # one pair
```

It checks body text at 7:1 on the page and panels, secondary and quiet text at 4.5:1 on every ground they land on, the label on the accent and on its hover step at 4.5:1, input borders and the focus ring at 3:1, and state colours as text. "Outside sRGB, clipped" in the output means the chroma is too high for that lightness and hue; lower it until the note goes.

Then look at it: open `assets/theme-preview.html` (or the project's own page) in both modes. Numbers do not show that the accent glares or the greys look dirty.

### 6. Wire it and remove drift

- Wiring for plain CSS, Tailwind v4 (`@theme`), Tailwind v3 (config), shadcn/ui variable names, React Native and JSON exports is in `references/wiring.md`. One source of truth; everything else is generated from it or points at it.
- Migrate usage with `references/drift.md`: highest-scoring category first, one category per commit, visual check after each. Re-run `find-drift.mjs` and report the before and after numbers.
- A value that is truly local (an optical 3px nudge) stays, with a `drift-ok: reason` comment on its line so the scanner and the next reader both know.

### 7. Lock it

Write a `DESIGN.md` at the project root from `assets/DESIGN.md`, filled from the built token file (never from intentions), and make sure the project's agent instructions point to it with one line: "Before building or changing UI, read DESIGN.md." Details, including how to apply an existing brand and how to record a user's corrections as rules, are in `references/brand-and-design-md.md`. If a `DESIGN.md` already exists, do not overwrite it silently: show the difference and ask whether to refresh, merge or replace.

## Rules that hold everywhere

1. **One source of truth.** One token file (or folder with one entry point). A second file defining the same thing is drift on arrival.
2. **Components read semantic or component tokens only.** A primitive in a component is a hard-coded value with extra steps.
3. **Every repeated visual value is a token; a value used once is not.** Tokens for everything is as useless as tokens for nothing.
4. **Colour tokens come in pairs.** Anything that can be a background has a named foreground that passes on it (`--accent` with `--accent-ink`). Never compose text and ground from two unrelated tokens and hope.
5. **Three surfaces, three inks, two lines, one accent, three states.** Add a role only when a screen needs it and name the need.
6. **Scales are closed.** Spacing, type, radius, shadow, duration and z-index each have a fixed set of steps. A new value means choosing the nearest step or, if it keeps recurring, adding a named step on purpose.
7. **Opaque colours.** Alpha is for overlays and shadows. A text colour defined with alpha has no fixed contrast.
8. **Themes change values, never names.** If a theme needs a token the base lacks, add it to the base first.
9. **Fonts are tokens with fallbacks of the same build**, and the first face in the stack covers every language shipped. For Vietnamese, check the font has the Vietnamese subset and keep heading line-height at 1.15 or more so stacked marks do not collide.
10. **Check in both modes, on every ground.** Quiet text that passes on the page often fails on the sunken band or the selected row.

## The ready themes

Each file sets the colour roles, the three shadows, the font roles and the radii, has its contrast ratios stamped at the bottom, and names the font stylesheet to load in a `Load:` comment. Load one after the base tokens; it wins in every mode because the base file's dark selectors carry no extra weight.

| Theme | Mode | Character | Suits |
| --- | --- | --- | --- |
| `fjord` | light | cool blue-grey paper, petrol accent, small radius | B2B product pages, logistics, finance tools |
| `workbench` | light and dark | near-neutral greys, cobalt action, tight radius | dashboards, admin, internal tools |
| `orchard` | light | leaf-tinted paper, deep green ink, plum accent, big radius | food, markets, community, education |
| `oxblood` | dark | deep red ground, pale warm ink, apricot accent, square | restaurants, wine, venues, fashion |
| `night-shift` | dark | blue-slate, soft white ink, amber action | developer tools, monitoring, media apps |
| `folio` | light and dark | neutral page, blue-black ink, deep green links, serif text | docs, long articles, books, changelogs |
| `marigold` | light | full yellow ground, near-black ink, cobalt action, square | events, campaigns, launches |
| `lido` | light | pool-blue paper, navy ink, rose accent, very round | learning apps, family products, clubs |

They are starting points with a point of view, not a menu to rotate through. Change the accent hue or a face to fit the subject, then re-run the contrast check and re-stamp. To make a new one, copy the nearest file and follow "Making a theme" in `references/colour-ramps.md`.

## Reference files

| File | Read when |
| --- | --- |
| `references/architecture.md` | setting up or restructuring the layers; naming anything; deciding whether something deserves a token |
| `references/scales.md` | choosing type, spacing, radius, shadow, motion, z-index or breakpoint values |
| `references/colour-ramps.md` | building ramps, tinting neutrals, deriving dark mode, making or editing a theme, theme switching |
| `references/wiring.md` | connecting tokens to plain CSS, Tailwind, shadcn/ui, React Native, or exporting JSON |
| `references/drift.md` | measuring and removing hard-coded values; keeping them out |
| `references/brand-and-design-md.md` | applying an existing brand; writing or updating `DESIGN.md`; recording corrections as rules |

Sibling skills: `ui-craft` decides what the design should be and uses these tokens to build it; `page-templates` ships pages built on the same token names; `motion-craft` owns how the motion tokens are used; `ui-audit` reviews the result.

## Done when

- There is exactly one token source, in three layers, and no component references a primitive.
- `contrast.mjs` exits 0 for every mode, and the ratios are stamped in the file.
- `find-drift.mjs` was run before and after, the numbers are reported, and remaining hits carry a reason.
- Both modes (if there are two) were looked at in a browser, including a form, a table and an error state.
- `DESIGN.md` exists, matches the token file, and the project's agent instructions point to it.
