# Applying a brand and writing DESIGN.md

Read this when a brand already exists and must be turned into tokens, when extracting a system from code that has none, and when writing or updating the `DESIGN.md` that locks the system for later sessions.

## Applying an existing brand

A brand usually arrives as a logo, one or two hex values, and perhaps a typeface. That is three or four primitives, not a system. The work is deciding what role each one can honestly play and deriving the rest around it.

### 1. Collect what is fixed

- The exact brand colours, as given. Record them as primitives and never adjust them: `--brand: #e4002b;`. If the interface needs a darker or lighter relative, that is a new step beside it, not a correction of it.
- The typefaces, their licence (web use allowed or not), and which languages they cover.
- Any written rule: clear space, colours that may not touch, a tone of voice. These go into `DESIGN.md` verbatim.
- What already exists in the wild (site, app, printed matter). Where the guideline and the product disagree, ask which one wins before building.

### 2. Give each colour a role it can carry

Convert each brand colour to OKLCH and measure it against the intended ground (`node scripts/contrast.mjs --pair "#e4002b" "#ffffff"`).

| The brand colour | What it can be | What to derive |
| --- | --- | --- |
| Reaches 4.5:1 on the ground (deep blue, green, burgundy) | `--accent` and `--link` as it stands | hover step, soft tint, a lighter step for dark mode |
| Mid-tone, between 3:1 and 4.5:1 (most logo blues and oranges) | button fills with a dark label if that passes, large type, marks, focus ring | a darker step of the same hue for `--link` and for white-label buttons; keep the true colour as `--brand` for the logo and large fills |
| Light or bright, under 3:1 (yellow, lime, sky, pink) | a ground: bands, hero, highlights, with dark ink on it | a dark relative (L about 40%) for the action role, or choose the action colour from the brand's secondary; never white text on it |
| Very dark (navy, near-black) | `--ink`, or a dark ground | a livelier relative or the secondary colour as the accent |
| Red, green or amber | the accent, with care | move the clashing state hue away and make states carry icon and words |
| Two colours of equal weight | one action colour, one surface or illustration colour under about 10% of a screen | decide which is which once and write it down |

The frequent mistake is to make the logo colour the accent because it is the logo colour, then discover that links fail contrast and the page looks like a warning. The logo keeps its colour. The interface gets a colour that works, visibly from the same family.

### 3. Derive the neutrals from the brand

Tint the neutral ramp toward the brand hue or its neighbour (chroma 0.005 to 0.015) so the greys do not look borrowed. A warm brand on cool default greys is the usual reason a branded page still looks generic.

### 4. Type

- If the brand face may be used on the web, it takes `--font-display`. Use it for body text only if it was drawn for text; many brand faces are display cuts.
- If it may not be used (no web licence, or only an outline in the logo), do not imitate it with a near copy. Choose a face that sits well beside the logo and say so.
- Language coverage decides more than taste. If the brand face lacks Vietnamese, the browser substitutes glyph by glyph and words come out in two typefaces. Give the affected language its own stack:

  ```css
  :root { --font-display: "Brand Sans", system-ui, sans-serif; }
  :root:lang(vi) { --font-display: "Be Vietnam Pro", system-ui, sans-serif; --leading-tight: 1.2; }
  ```

  Pick the stand-in for similar proportions and weight, and check headings with stacked marks.

### 5. Build, verify, record

Place the brand step on the accent ramp, fill the semantic layer, run the contrast script in every mode, and look at the result beside the logo. Then write `DESIGN.md`, including the mapping from brand colour to role and the reason for any derived step, so the next session does not "fix" it back.

## Extracting a system from existing code

When a product has screens but no tokens, the system already exists implicitly. Recover it; do not replace it.

1. Inventory the values in use (the commands under "Inventory before replacing" in `drift.md`), and look at the two or three screens that are considered the best ones. They are the reference; the average of all screens is not.
2. Cluster the values into roles. Name each cluster with the contract in `architecture.md`, or with the project's own words if it has them.
3. Choose one value per role: the most frequent on the reference screens, snapped to the scale. Check contrast and fix failures now, saying so, because a migration is the one time everyone expects pixels to move.
4. Write the token file from those choices. It should reproduce the reference screens almost exactly.
5. Show the user the proposed roles and the visible differences before migrating usage. Then migrate by the procedure in `drift.md`.
6. Write `DESIGN.md` from the finished file.

State what was found and what was normalised: "23 greys became 6 roles; body text was 14px on four screens and 16px on nine, now 16px; three button radii became one."

## DESIGN.md

`DESIGN.md` is the system in a form a person or an agent reads before touching the interface. The token file says what the values are; this file says what they are for, what is deliberately absent, and why. It lives at the project root, is written in plain Markdown, and is committed.

### What it contains

The template is `assets/DESIGN.md`. Its sections:

1. **Subject and character**: what the product is, who uses it where, and the tone in a few adjectives with what each rules out.
2. **Colour**: the role table (token, light value, dark value, use), the posture (how much of a screen each takes), and the brand mapping.
3. **Type**: faces and their roles, the scale with what each step is for, weights, language notes.
4. **Space and layout**: the scale, the container, the grid, section rhythm, density.
5. **Shape and elevation**: radius by level, border rules, the three shadows and when each applies.
6. **Motion**: the tokens and the product's stance (what moves, what never does).
7. **Components**: the recipe for each recurring component in terms of tokens, with its states.
8. **Do and don't**: the product-specific rules, each with its reason.
9. **Decisions**: a dated log of choices and corrections.
10. **Changing the system**: where the source file is and the steps to follow.

### How to write it

- Write it from the built token file and the built screens, never from the plan. A document that describes intentions drifts from the code on the first day. Copy values out of the file; do not retype them from memory.
- Exact values, exact names. "A warm off-white" is a mood; "`--bg` `oklch(97% 0.008 85)` `#f7f5f0`" is a system.
- Every rule carries its reason in a clause: "No cards on the landing page: the product is one continuous timetable, and boxes would cut it up." A rule without a reason is followed blindly or dropped; one with a reason can be applied to a case nobody foresaw.
- Say what is absent on purpose. "No second accent. No gradients. No icons in navigation." Absences are what a later session is most likely to "improve".
- Keep it to what a session needs to act: two to four hundred lines for a large product, under a hundred for a small one. Do not paste the whole token file; link to it and list the roles.
- Paste the contrast stamp from the token file, so the verified pairs are on record.

### Recording corrections

When the user corrects a design choice, the correction is worth more than anything inferred, and it is lost unless written down. Add it to the decisions log the moment it is made, as a rule with a reason and a date:

```markdown
- 2026-03-14: Headings are sentence case, never title case. Reason: the owner reads title case as "American marketing".
- 2026-03-14: Tables use hairlines between rows, no zebra striping. Reason: striping fought the selected-row tint.
- 2026-04-02: `--accent` moved from hue 215 to 200 (greener). Reason: it sat too close to a competitor's blue. Contrast re-stamped.
```

If the correction contradicts an existing rule, replace the rule and keep one line of history. Two rules that disagree are worse than none.

### Keeping it true

- Change the token file and `DESIGN.md` in the same commit. A value that differs between them means one is wrong, and the reader cannot tell which.
- When a `DESIGN.md` already exists, do not regenerate over it. Diff the proposed version against the current one and ask whether to refresh the values, merge sections, or replace it. Hand-written rules and the decisions log are never dropped by a refresh.
- Order of authority for a session: the user's instruction now, then `DESIGN.md`, then the token file, then habit. When an instruction overrides the document, update the document before finishing.
- Make sure it is found. Add one line to the project's agent instructions file (`AGENTS.md`): "Before building or changing UI, read DESIGN.md and use the tokens in `<path to token file>`."
- A quick honesty check after any refresh: pick five tokens at random and compare the document's value with the file's.
