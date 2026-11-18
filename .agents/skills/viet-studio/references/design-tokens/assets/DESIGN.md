# Design system: {product name}

Source of truth: `{path/to/tokens.css}`. This file explains that one; if they disagree, fix whichever is wrong in the same commit.
Last updated: {YYYY-MM-DD}

<!-- How to fill this in: copy values from the built token file, never from memory.
     Delete any section the product does not use, and delete these comments when done.
     Every rule gets its reason in a clause. -->

## 1. Subject and character

- **What it is:** {one sentence: the product and the main thing people do with it}
- **Who uses it, where:** {audience and situation: on a phone at the dock, at a desk all day, once a year}
- **Kind of surface:** {marketing page | product UI | reading page | mixed: which parts are which}
- **Character:** {adjective}, which rules out {what}; {adjective}, which rules out {what}; {adjective}, which rules out {what}
- **The one thing it is recognised by:** {the signature: a typeface at a scale, a ground colour, a way of showing the product}

## 2. Colour

Posture: {restrained | committed | drenched}. {One sentence: which colour covers how much of a screen.}
Default mode: {light | dark | follows the system}. Reason: {where it is used}.

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `--bg` | {oklch} {hex} | {oklch} {hex} | page ground |
| `--surface` | | | panels, cards, inputs |
| `--sunken` | | | bands, wells, code |
| `--ink` | | | text |
| `--ink-2` | | | secondary text |
| `--ink-3` | | | captions, meta, placeholders; nothing fainter is text |
| `--line` | | | hairlines |
| `--line-strong` | | | input borders, table head rule |
| `--accent` | | | {the primary action; the current selection}. Nothing else. |
| `--accent-ink` | | | text on the accent |
| `--accent-soft` | | | selected rows, active navigation |
| `--link` | | | link text |
| `--focus` | | | focus ring, 2px with 2px offset |
| `--ok` / `--warn` / `--err` | | | state text and icons, always with words |
| `--ok-soft` / `--warn-soft` / `--err-soft` | | | state grounds, with `--ink` on top |

Brand mapping: {brand colour name and hex} is used as {role}. {If a derived step is used for text or buttons, say which and why.}

Contrast (from `contrast.mjs --stamp`, {date}):

```text
{paste the contrast block from the token file}
```

## 3. Type

| Role | Token | Face | Weights | Used for |
| --- | --- | --- | --- | --- |
| Display | `--font-display` | {face}, fallback {stack} | {600} | headings |
| Text | `--font-body` | {face}, fallback {stack} | {400, 600} | everything else |
| Mono | `--font-mono` | {face} | {400} | code, figures in columns; never labels |

Loaded from: {stylesheet address or self-hosted path}. Languages covered: {Latin, Vietnamese, ...}.

| Step | Size | Line height | Used for |
| --- | --- | --- | --- |
| `--text-xs` | | | |
| `--text-sm` | | | |
| `--text-md` | | | body |
| `--text-lg` | | | |
| `--text-xl` | | | |
| `--text-2xl` | | | |
| `--text-3xl` | | | |

Rules: {heading case; tracking; maximum line length `--measure`; numerals; anything specific to a language}

## 4. Space and layout

- Scale: `--space-1` to `--space-9` = {4, 8, 12, 16, 24, 32, 48, 72, fluid 72 to 128}. No other values.
- Container: `--container` {72rem}, gutter `--gutter` {clamp(1rem, 4vw, 3rem)}.
- Grid: {12 columns, 24px gap | sidebar 240px plus fluid main | single column of 66ch}.
- Rhythm: {8 inside a group, 24 between groups, `--space-9` between sections}.
- Density: `--control` {44px}; table rows {44px}; card padding {`--space-5`}.
- Breakpoints: {40rem, 64rem, 80rem}, and what changes at each.

## 5. Shape and elevation

- Radius: `--radius-s` {4px} controls, `--radius-m` {8px} cards, `--radius-l` {14px} large frames, pills only on {chips, switches}.
- Borders: 1px `--line`; inputs `--line-strong`. {Border or shadow on a card, which one, and why.}
- Shadows: `--shadow-1` {resting interactive card}, `--shadow-2` {menus, popovers}, `--shadow-3` {dialogs}. In dark mode elevation is a lighter surface with a hairline ring.

## 6. Motion

- Tokens: `--dur-fast` {100ms}, `--dur` {160ms}, `--dur-slow` {320ms}; `--ease`, `--ease-in`, `--ease-in-out`.
- Stance: {what moves: menus, dialogs, state changes. What never moves: text on scroll, layout on hover.}
- Reduced motion: {what remains: instant state changes, opacity only}.

## 7. Components

<!-- One short recipe per recurring component, in tokens. Add the ones the product has. -->

**Button.** Height `--control`, radius `--radius-s`, padding `0 --space-5`, weight 600. Primary: `--accent` with `--accent-ink`, hover `--accent-hover`. Quiet: transparent with `--line-strong` border and `--ink`. One primary button per view. States: hover, focus-visible, active, disabled, loading.

**Field.** Height `--control`, radius `--radius-s`, `--surface` with `--line-strong` border, label above in `--text-sm` 600, help and error below in `--text-sm`. Error: `--err` border and message with an icon.

**Card.** {`--surface`, 1px `--line`, `--radius-m`, padding `--space-5`.} Used only for {independent, clickable items}; not for layout.

**Table.** {Row height, hairlines between rows, head rule in `--line-strong`, numbers right-aligned in tabular figures, selected row `--accent-soft`.}

**{Component}.** {recipe}

## 8. Do and don't

| Do | Don't | Reason |
| --- | --- | --- |
| {Use the accent only for the action and the selection} | {Accent-coloured headings or icons} | {it stops marking what can be pressed} |
| {...} | {...} | {...} |

Absent on purpose: {no second accent; no gradients; no icons in navigation; no cards on the home page}, because {reason}.

## 9. Decisions

<!-- Newest first. Every correction from the owner goes here the moment it is made, as a rule with a reason. -->

- {YYYY-MM-DD}: {decision}. Reason: {why}.

## 10. Changing the system

1. Edit `{path/to/tokens.css}`; never add a value in a component.
2. Run `node {path}/contrast.mjs {path/to/tokens.css} --stamp` and fix any failure at the token.
3. Run `node {path}/find-drift.mjs {src} --tokens {path/to/tokens.css}`; the counts should not rise.
4. Look at {the main screens} in each mode.
5. Update this file in the same commit, including the contrast block and a line under Decisions.
