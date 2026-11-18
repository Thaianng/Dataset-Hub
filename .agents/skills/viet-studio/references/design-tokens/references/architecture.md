# Token architecture and naming

Read this when setting up or restructuring the layers, naming a token, or deciding whether a value deserves to be one.

## The three layers

```css
/* 1. primitive: a raw value, no meaning */
--neutral-700: oklch(39% 0.016 235);

/* 2. semantic: what the value is for */
--ink-2: var(--neutral-700);

/* 3. component: one component's own knob, only where needed */
--field-label-ink: var(--ink-2);
```

| Layer | Answers | Who may reference it | Changes when |
| --- | --- | --- | --- |
| Primitive | what values exist | the semantic layer, and nothing else | the palette or type family is redrawn |
| Semantic | what a value is for | components, pages, component tokens | the theme or mode changes |
| Component | how one component deviates | that component only | that component is restyled or themed alone |

The direction is one way: component reads semantic, semantic reads primitive. A reference that skips a layer downward (a component reading `--neutral-700`) works today and breaks on the first theme, because the theme moves `--ink-2` and the component does not follow.

Keep chains short. `component -> semantic -> primitive` is the longest a lookup should be; an alias that points at an alias that points at an alias is a sign two names mean the same thing and one should go.

A small product can skip the primitive layer and write values straight into semantic tokens, as the ready themes in `assets/themes/` do. That is still a sound system: the rule is that components never see a raw value, not that every project needs a 13-step ramp.

## What deserves a token

Make a token when at least one of these is true:

- the value appears in three or more places and means the same thing in each;
- the value must change with the theme, the mode or the brand;
- the value is a decision someone would want to find and change later (the measure, the control height, the section gap).

Do not make a token when the value is used once, is derived from its context (an optical 1px nudge, an icon's own offset), or is structural rather than visual (`flex: 1`, `inset: 0`, `width: 100%`, a 1px hairline, `border-radius: 50%` on an avatar).

A useful test for a suspected token: can you finish the sentence "this is the ... for ..."? "The radius for controls" is a token. "The 13 pixels I needed here" is not.

## The semantic contract

These are the names in `assets/tokens.css`. `page-templates` uses the same ones, so a theme written against this list restyles those pages too.

| Token | Role | Pairs with |
| --- | --- | --- |
| `--bg` | the page ground | `--ink`, `--ink-2`, `--ink-3`, `--link` |
| `--surface` | panels, cards, inputs, table bodies; one step above the ground | the same inks |
| `--sunken` | bands, wells, code blocks; one step below | `--ink`, `--ink-3` |
| `--ink` | primary text | every surface, at 7:1 on `--bg` and `--surface` |
| `--ink-2` | secondary text: leads, descriptions | 4.5:1 on `--bg` and `--surface` |
| `--ink-3` | the quietest text: captions, meta, placeholders | 4.5:1 on all three surfaces |
| `--line` | separators and card edges | decorative, no minimum |
| `--line-strong` | edges that must be found: input borders, table head rule | 3:1 on `--bg` and `--surface` |
| `--accent` | the primary action, the current selection | `--accent-ink` on top; 3:1 against `--bg` |
| `--accent-hover` | the accent under the pointer | `--accent-ink` |
| `--accent-ink` | text and icons on `--accent` | 4.5:1 |
| `--accent-soft` | selected rows, active navigation, tints | `--ink` at 4.5:1 |
| `--link` | link text | 4.5:1 on `--bg` and `--surface` |
| `--focus` | the focus ring | 3:1 on `--bg` and `--surface` |
| `--ok`, `--warn`, `--err` | state as text or icon | 4.5:1 on `--bg` |
| `--ok-soft`, `--warn-soft`, `--err-soft` | state as a ground | `--ink` at 4.5:1 |
| `--font-display`, `--font-body`, `--font-mono` | type roles | |
| `--weight-head`, `--tracking-head` | heading weight and letter-spacing | |
| `--text-xs` to `--text-3xl` | the type scale | |
| `--leading-tight`, `--leading-snug`, `--leading-body` | line heights | |
| `--measure` | the longest line of running text | |
| `--space-1` to `--space-9` | the spacing scale | |
| `--radius-s`, `--radius-m`, `--radius-l`, `--radius-full` | corner by nesting level | |
| `--shadow-1`, `--shadow-2`, `--shadow-3` | resting, raised, modal | |
| `--dur-fast`, `--dur`, `--dur-slow`, `--ease`, `--ease-in`, `--ease-in-out` | motion | |
| `--container`, `--gutter`, `--control` | page width, side padding, tappable height | |
| `--z-raised` to `--z-tooltip` | stacking levels | |

About forty colour-independent names and twenty colour names cover nearly every screen. When the count passes a hundred, look for value-named tokens and one-off component tokens before adding more.

`scripts/contrast.mjs` checks exactly the pairs in the right-hand column. If you add a colour role, add its pair to the `PAIRS` list at the top of that script in the same change, or the new role is the one nobody verifies.

## Naming

Name the job, not the value, and keep one grammar throughout.

| Do | Don't | Why |
| --- | --- | --- |
| `--ink-2` | `--gray-700`, `--text-dark-grey` | the value will change; the role will not |
| `--radius-m` | `--radius-8` | a number in the name is a second copy of the value |
| `--accent` | `--blue`, `--brand-blue-button` | the brand may stop being blue |
| `--err` | `--red` | red is also a brand colour somewhere |
| `--space-5` | `--space-24`, `--spacing-large-2` | steps are ordinal; pixel names lie after the first change |
| `--surface` | `--white`, `--card-bg-light` | it is not white in dark mode |
| `--shadow-2` | `--shadow-md-soft-blue` | describe the level, not the recipe |

Conventions used here, in case you extend the set:

- Lower-case, hyphenated, no prefix. Add a short prefix (`--ac-ink`) only when the tokens will share a page with someone else's CSS.
- Emphasis steps are numbered from strongest: `--ink`, `--ink-2`, `--ink-3`. Size steps use T-shirt sizes for type and radius (`xs` to `3xl`, `s` `m` `l`) and ordinals for space, shadow and z-index.
- A foreground that belongs to a ground takes the ground's name plus `-ink`: `--accent-ink`. A quiet ground variant takes `-soft`: `--err-soft`.
- State variants go last: `--accent-hover`, `--field-border-focus`.
- Primitives are the only names with a numeric step from a ramp: `--neutral-700`, `--accent-600`. That makes a primitive used in a component easy to find: `scripts/find-drift.mjs` reports any `var(--name-NNN)` outside the token file.

If the project already has names (`--background`, `--foreground`, `--primary` from a component library, or an in-house set), keep them. Renaming a working system to match this one is churn; the layering and the pairing are what matter.

## Component tokens

Add one only when a component must differ from the semantic default, or must be themable on its own.

```css
:root {
  --button-height: var(--control);
  --button-radius: var(--radius-s);
  --button-bg: var(--accent);
  --button-bg-hover: var(--accent-hover);
  --button-ink: var(--accent-ink);

  --field-height: var(--control);
  --field-border: var(--line-strong);
}

.btn-primary {
  min-height: var(--button-height);
  border-radius: var(--button-radius);
  background: var(--button-bg);
  color: var(--button-ink);
}
.btn-primary:hover { background: var(--button-bg-hover); }
```

Rules that keep this layer small:

- Grammar: `--component-part-state`, with part and state optional: `--field-border`, `--field-border-focus`, `--tab-ink-active`.
- The value is always a semantic token (or a calculation on one), never a literal and never a primitive.
- Variants set the component token, not new properties. A danger button is `--button-bg: var(--err)` on `.btn-danger`, and the rule that paints the button does not change.
- If two components would get the same token with the same value (`--card-radius` and `--panel-radius` both `--radius-m`), neither needs one yet. Use the semantic token until they diverge.
- Do not generate a full matrix (`--button-primary-sm-hover-border-color`). A token nobody will ever change alone is a line of noise.

Component-scoped overrides are also how a section departs from the page without a second theme:

```css
.promo { --surface: var(--accent-soft); --line: transparent; }   /* everything inside follows */
```

## Adding a role

When a screen seems to need a colour or size the contract lacks:

1. Check that an existing role does not fit. Most "new" colours are `--ink-3`, `--accent-soft` or `--sunken` seen in a new place.
2. Name the need in the terms above. If the only honest name describes the value ("the slightly bluer grey"), it is not a role.
3. Add it to the base file in every mode, with its pair, and add the pair to the contrast script.
4. Record it in `DESIGN.md` with one line on when to use it.

Common legitimate additions: `--info` and `--info-soft` when a product has neutral notices; `--overlay` for the scrim behind a dialog (the one place alpha belongs in a colour token); `--data-1` to `--data-6` for chart series; `--ink-disabled` if disabled text must be distinguishable from quiet text.

## File layout

One file is right until it passes about 300 lines; after that, split by layer and keep a single entry point so there is still one thing to import.

```text
styles/
  tokens.css            entry: @import the three files below, in order
  tokens/primitives.css
  tokens/semantic.css   light values, then the dark blocks
  tokens/components.css
  themes/brand-b.css    optional: overrides semantic names only
```

Order matters twice: primitives before semantic before component, and the dark blocks after the light block so they win by position (their selectors carry no extra weight; see `colour-ramps.md`).

## Signs the architecture is wrong

| Symptom | Cause | Repair |
| --- | --- | --- |
| A theme change needs edits in component files | components read primitives or literals | route them through semantic tokens; run the drift scan |
| `dark:` variants or `[data-theme=dark] .card { ... }` rules all over the components | colours are not semantic, so each component flips itself | move the flip into the token file; the component rules lose their dark branches |
| Nobody knows whether to use `--gray-600` or `--gray-700` for captions | value names with no role | add `--ink-3`, point it at one of them, ban the primitives outside the token file |
| Hundreds of tokens, most used once | a token per component per property | delete single-use tokens; inline their value as the semantic token |
| Two files both define `--primary` | a second system was added beside the first | pick one as the source, turn the other into aliases, then remove the aliases |
| Text contrast differs between pages with the "same" colours | text colours defined with alpha, or text and ground picked from unrelated tokens | make text colours opaque; pair every ground with a named ink |
| The same hex appears as three different tokens | roles were split by component instead of by meaning | merge to one semantic role; keep a component token only where one really diverges |

## Renaming and removing

Tokens are an interface, so change them the way you would change one.

1. Add the new name and point the old name at it: `--text-muted: var(--ink-3); /* deprecated: use --ink-3 */`.
2. Migrate usage (a project-wide replace of `var(--text-muted)` is safe because the value is identical).
3. Remove the alias once a search finds no references, in its own commit.

To find tokens that are defined and never used, and uses of names that do not exist:

```bash
# defined but unused (run from the project root; adjust the path to the token file)
grep -oE '(^|[;{[:space:]])--[a-z0-9-]+[[:space:]]*:' src/styles/tokens.css | grep -oE '\-\-[a-z0-9-]+' | sort -u | while read -r t; do
  n=$(grep -rF -e "var($t)" -e "var($t," src | wc -l); [ "$n" -eq 0 ] && echo "unused: $t"
done

# used but never defined (a typo is not an error: the property silently falls back)
grep -rhoE 'var\(--[a-z0-9-]+' src | sed 's/var(//' | sort -u | while read -r t; do
  grep -rqE -e "(^|[;{[:space:]])$t[[:space:]]*:" src || echo "undefined: $t"
done
```

Read both lists as candidates. A token set from JavaScript or used only through a fallback (`var(--x, 4px)`) shows up as undefined, and a freshly added starter file lists most of its tokens as unused until the screens exist.

The second check matters more than it looks: `color: var(--ink3)` is not an error, it is just the inherited colour, and nothing will tell you.
