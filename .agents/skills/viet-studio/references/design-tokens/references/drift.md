# Detecting and removing drift

Read this when measuring how far a codebase has wandered from its tokens, when migrating hard-coded values, and when setting up a guard so they stay out.

Drift is any visual value written by hand where a token exists or should exist: a hex in a component, `padding: 13px`, `bg-indigo-500`, `z-index: 9999`. Each one is a place the next theme, rebrand or dark mode will miss. It rarely arrives as one bad change; it arrives as forty reasonable ones.

## Measure

```bash
node scripts/find-drift.mjs src --tokens src/styles/tokens.css
node scripts/find-drift.mjs src app --scale 4,8,12,16,24,32,48,64 --max 20
node scripts/find-drift.mjs src --json > drift-before.json
```

- `--tokens` names the file or files (comma-separated) where literals are allowed. Without it the scanner skips files named `tokens.*`, `theme.*`, `variables.*`, `colors.*`, `palette.*`, `tailwind.config.*` and anything under a `tokens/` or `themes/` folder.
- `--scale` is the project's own spacing steps in pixels. The default is the scale in `assets/tokens.css` (4, 8, 12, 16, 24, 32, 48, 72, plus 96 and 128 for sections).
- It reads CSS, SCSS, Less, HTML, JS and TS (including JSX), Vue, Svelte, Astro and MDX; skips `node_modules`, build output, comments and lines that define a custom property; and exits 1 when anything is found.

| Category | Catches | Usual repair |
| --- | --- | --- |
| `colour-literal` | hex, `rgb()`, `hsl()`, `oklch()` outside the token file | the semantic role; if none fits, see "when a value has no token" |
| `tailwind-arbitrary` | `p-[13px]`, `text-[#123456]`, `rounded-[10px]` | the themed utility; `[var(--x)]` forms are not counted |
| `tailwind-stock-colour` | `bg-indigo-500`, `text-zinc-400` | a role utility (`bg-accent`, `text-ink-3`) |
| `spacing-off-scale` | padding, margin, gap or offsets in px or rem that are not a step | snap to the nearest step |
| `font-size-literal` | `font-size: 15px`, `fontSize: 15` | a `--text-*` step |
| `font-family-literal` | a family named outside the token file | `--font-display`, `--font-body` or `--font-mono` |
| `radius-literal` | `border-radius: 12px` (0, 50% and pill values are allowed) | `--radius-s`, `-m`, `-l` |
| `shadow-literal` | a written-out `box-shadow` | `--shadow-1` to `-3`, or no shadow |
| `z-index-literal` | bare numbers other than -1, 0, 1 | a named `--z-*` level |
| `primitive-reference` | `var(--neutral-700)` in a component | the semantic token that points at it |
| `motion-literal` | durations and curves written out | `--dur*` and `--ease*` |

The score is hits per 100 non-blank lines scanned. Under 0.5 in a category is healthy, 0.5 to 2 is drifting, over 2 means the token for that category is missing, unknown to the team, or wrong for the job. A systemic score is a finding about the system as much as the code: if every component writes its own `font-size`, ask whether the scale has the sizes people need.

Every hit is a candidate. The scanner cannot tell an optical nudge from a mistake, and it will flag legitimate literals:

| Legitimate | Why | What to do |
| --- | --- | --- |
| Colours inside an illustration, a logo or a chart palette | they are content, not interface | move chart colours to `--data-*`; mark art with `drift-ok` or keep it in its own file passed to `--tokens` |
| A third party's required colour (a payment button, a social brand mark) | not yours to theme | `drift-ok: brand requirement` |
| `theme-color` meta, email templates, an SVG used through `<img>` | cannot read custom properties | `drift-ok`, and note in `DESIGN.md` that they must be updated by hand |
| A one-off optical correction (`margin-top: -1px`, `padding-top: 3px` to centre a glyph) | derived from one context | `drift-ok: optical` |
| Scrims and shadows built with alpha black | belong in a token, but one definition | define `--overlay` once; the rest are real drift |

The convention: a real one-off keeps its value with a comment on the same line, and the scanner skips that line.

```css
.logo-mark { margin-top: -1px; /* drift-ok: optical, cap height sits low in this face */ }
```

A `drift-ok` without a reason is drift with a permit. Review them when their count grows.

## What the scanner cannot see

Semantic drift uses tokens and is still wrong. Look for it by reading, and with these searches:

- The right value through the wrong role: `--err` used because the brand is red, `--ink-3` for disabled text, `--accent` on decoration, `--sunken` as a card. It works until the theme changes one of them.
- A role that exists and is bypassed: search for near-duplicates of a token's value (the hex of `--line` appearing as a literal border colour).
- The same decision made twice: two tokens with one value and overlapping jobs (`--border` and `--divider`, `--muted` and `--subtle`).
- Dark branches in components: `grep -rnE 'dark:|\[data-theme=.?dark.?\] \.|prefers-color-scheme' src --include='*.css' --include='*.tsx' --include='*.vue'` outside the token file. Each one is a colour that should have flipped in the token layer.
- Tokens that nothing uses, and names used but never defined: the two shell loops at the end of `architecture.md`.
- Inconsistent pairs: a button whose background is `--accent` and whose text is `--bg` (it happens to pass in light mode and fails in dark). Text on a role always uses that role's `-ink`.

## Inventory before replacing

Before changing code, list what is there. The inventory usually shows that forty values are six decisions.

```bash
# every distinct colour literal, most frequent first
grep -rhoiE '#[0-9a-f]{3,8}\b|rgba?\([^)]*\)|hsla?\([^)]*\)' src --include='*.css' --include='*.tsx' --include='*.vue' \
  | tr 'A-Z' 'a-z' | sort | uniq -c | sort -rn | head -40

# every distinct font-size, spacing value and radius
grep -rhoE 'font-size:\s*[^;]+' src | sort | uniq -c | sort -rn
grep -rhoE '(padding|margin|gap)[a-z-]*:\s*[^;]+' src | grep -oE '[0-9.]+(px|rem)' | sort | uniq -c | sort -rn
grep -rhoE 'border-radius:\s*[^;]+' src | sort | uniq -c | sort -rn
```

Then cluster:

- Colours: convert to OKLCH (`node scripts/contrast.mjs --pair "<colour>" "#fff"` prints the hex and the ratio; sort by ratio against white as a quick lightness order). Values within about 2 points of L and 0.01 of C that do the same job are one colour: nine greys between `#e5e5e5` and `#ebebeb` are one hairline. Map each cluster to a role. A cluster with no role is either a missing role or decoration to delete.
- Spacing: snap to the nearest step, and when a value sits between two steps let the role decide.

  | Found | Becomes | Note |
  | --- | --- | --- |
  | 3, 5 | 4 | |
  | 6, 7, 9, 10 | 8 | 6 inside a small control may be a real half step |
  | 11, 13, 14 | 12 | |
  | 15, 17, 18 | 16 | |
  | 20, 22, 25, 26 | 24 | 20 between items of one group may be 16 |
  | 28, 30, 36 | 32 | |
  | 40, 44, 50, 56 | 48 | 40 and 44 as a height are a control size, not spacing |
  | 60, 64, 80 | 72 | |

- Type: map sizes to the seven steps. 13 and 15 are the common strays; 13 becomes 12 or 14 by role (meta or label), 15 becomes 14 or 16 (dense UI or body).
- Radius: map to three levels by what the element is (control, card, frame), not by the nearest number.

Snapping changes pixels. That is the point, and it is also why each category gets its own commit and its own look.

## Migrate

Order by score, highest first, with colours first on a tie because they block theming and dark mode.

1. Fix the system before the code. If the inventory shows a role or a step people clearly needed, add it to the token file first. Migrating toward a system that lacks what the screens need creates new drift within a week.
2. One category per commit. Replace mechanically, from the inventory's mapping. Do not redesign while migrating; note design problems and leave them.
3. After each category, look. Capture the main screens before and after, at one desktop and one phone width, in each mode, and compare. Any visible change should be one the snap table predicted.
4. Re-run the scanner and `scripts/contrast.mjs`. Removing literals often surfaces a pair that was passing only by accident.
5. Components that read primitives go last: replacing `var(--neutral-700)` with `var(--ink-2)` changes nothing visible and is safe to do in bulk.

In Tailwind code, the same order applies: stock palette classes first (`text-gray-500` to `text-ink-3`), then `dark:` pairs collapse into single role classes, then arbitrary values.

Report with numbers, not adjectives:

```text
category               before   after   per 100 lines after
colour-literal            214       6   0.1   (6 marked drift-ok: chart art, payment badge)
spacing-off-scale          88       3   0.0
font-size-literal          61       0   0
tailwind-stock-colour     140       0   0
dark: branches in components  37    0
tokens: 61 defined, 0 unused, 0 undefined
contrast: all pairs pass in light and dark
```

## Keep it out

- Run the scanner in continuous integration. On a clean project, fail on any hit. On a project still migrating, ratchet: store the counts from `--json` and fail only when a category's count rises.

  ```bash
  node scripts/find-drift.mjs src --tokens src/styles/tokens.css --json > drift.json || true
  node -e "
    const now = require('./drift.json').categories, base = require('./drift-baseline.json').categories;
    const worse = Object.keys(now).filter(k => now[k].count > (base[k]?.count ?? 0));
    if (worse.length) { console.error('Drift rose in: ' + worse.join(', ')); process.exit(1); }"
  ```

- In Tailwind v4, remove the stock namespaces (`--color-*: initial` and the others in `wiring.md`). A class that does not exist cannot be used.
- Make the right thing the short thing. `var(--space-4)` loses to `16px` when the token name is long or hard to remember; short ordinal names and editor autocomplete do more than a rule.
- Keep `DESIGN.md` current and have the agent instructions point to it. Most drift from generated code comes from a session that never saw the system.
- When a new value is truly needed, the path is: add the token (or the step) on purpose, in the token file, with a line in `DESIGN.md`. A literal with a promise to tokenise later stays a literal.
