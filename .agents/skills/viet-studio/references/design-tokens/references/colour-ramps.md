# Colour ramps, dark mode and themes

Read this when building ramps, tinting neutrals, deriving a dark mode, making or editing a theme, or wiring the mode switch.

## Contents

1. Why OKLCH, and its one trap
2. The neutral ramp
3. The accent ramp
4. From ramp to roles
5. State colours
6. Contrast targets
7. Deriving dark mode
8. The mode switch
9. Making a theme
10. Wide gamut and old targets

## 1. Why OKLCH, and its one trap

`oklch(L C H)` separates the three things you actually adjust: lightness (0% to 100%), chroma (0 is grey, about 0.2 is vivid, 0.3 is rare) and hue (degrees). Its lightness is perceptual, so two colours at the same L look equally light whatever their hue, and a ramp with even L steps looks even. HSL fails both: `hsl(60 100% 50%)` yellow and `hsl(240 100% 50%)` blue share "50% lightness" and differ more than tenfold in luminance.

The trap is gamut. Not every L, C, H combination exists on an sRGB screen. Ask for more chroma than a hue can give at that lightness and the browser clips it, shifting the colour you see away from the one you wrote. Maximum sRGB chroma, computed:

| Hue | L 30% | L 45% | L 60% | L 75% | L 90% |
| --- | --- | --- | --- | --- | --- |
| 25 red | 0.12 | 0.18 | 0.24 | 0.15 | 0.05 |
| 55 orange | 0.08 | 0.11 | 0.15 | 0.17 | 0.06 |
| 85 yellow | 0.06 | 0.09 | 0.12 | 0.15 | 0.11 |
| 110 lime | 0.07 | 0.10 | 0.13 | 0.16 | 0.20 |
| 145 green | 0.10 | 0.14 | 0.19 | 0.24 | 0.20 |
| 180 teal | 0.06 | 0.08 | 0.11 | 0.14 | 0.16 |
| 215 petrol | 0.05 | 0.08 | 0.11 | 0.13 | 0.08 |
| 250 blue | 0.09 | 0.13 | 0.17 | 0.13 | 0.05 |
| 265 cobalt | 0.21 | 0.31 | 0.22 | 0.13 | 0.05 |
| 300 violet | 0.16 | 0.24 | 0.26 | 0.15 | 0.06 |
| 330 magenta | 0.14 | 0.21 | 0.27 | 0.25 | 0.08 |
| 355 rose | 0.13 | 0.19 | 0.25 | 0.17 | 0.06 |

Three things follow. A dark teal or petrol can never be vivid, so do not fight it. Yellows and limes are only vivid when light, which is why a yellow brand colour belongs on grounds, not on text. And a ramp cannot hold one chroma from top to bottom; it has to taper at both ends.

`scripts/contrast.mjs` prints "outside sRGB, clipped" for any token past the limit. Lower C until the note goes.

## 2. The neutral ramp

Pure grey (`C = 0`) beside a coloured accent looks dead. Give the neutrals a trace of one hue, usually the accent's or its warm or cool neighbour, so greys and colours belong to one family.

| Step | L | C | Typical role |
| --- | --- | --- | --- |
| 0 | 99.3% | 0.003 | surface (light) |
| 50 | 97% | 0.006 | page ground (light) |
| 100 | 93.5% | 0.009 | sunken (light); ink (dark) |
| 200 | 88% | 0.011 | hairline (light) |
| 300 | 79% | 0.013 | secondary ink (dark) |
| 400 | 69% | 0.015 | quiet ink (dark) |
| 500 | 59% | 0.016 | strong line, both modes |
| 600 | 49% | 0.016 | quiet ink (light) |
| 700 | 39% | 0.016 | secondary ink (light) |
| 800 | 29% | 0.014 | hairline (dark) |
| 900 | 21% | 0.013 | ink (light); surface (dark) |
| 950 | 17% | 0.011 | page ground (dark) |
| 1000 | 13.5% | 0.009 | sunken (dark) |

- Chroma between 0.003 and 0.02 is a tint you feel without naming. From 0.02 to 0.04 the page is visibly coloured (leaf paper, pool blue), which is a commitment and should be made on purpose. Above that it is a drenched ground and the ramp is no longer neutral.
- Taper the chroma toward both ends. The same C that reads as a clean tint at 60% turns near-white pink or near-black muddy.
- No pure `#fff` and no pure `#000`. The lightest step stays under 100% and the darkest stays above 12%, so there is room for a highlight above and a shadow below.
- Warm neutrals (hue 50 to 90) suit food, craft, print and people. Cool neutrals (220 to 265) suit tools, data and finance. A green or violet tint is a stronger statement; make it only when the subject asks.
- Steps are closer together at the light end because that is where surfaces live: ground, surface, sunken and hairline need four distinct values within about 12 points of L.

## 3. The accent ramp

One hue, eight steps, with the widest chroma in the middle.

| Step | L | Chroma (as a share of the hue's limit) | Role |
| --- | --- | --- | --- |
| 100 | 93% | low, 0.03 to 0.04 | soft tint (light) |
| 200 | 86% | 0.05 to 0.06 | hover tint, chart fill |
| 300 | 79% | 60% to 90% | link, focus, hover (dark) |
| 400 | 72% | 70% to 100% | accent (dark) |
| 500 | 54% | 80% to 100% | focus ring (light), large fills |
| 600 | 45% | 80% to 100% | accent and link (light) |
| 700 | 38% | 80% to 100% | hover (light) |
| 900 | 27% | 0.04 to 0.06 | soft tint (dark) |

- Start from the one colour you are sure of (the brand hex, or the hue chosen in the design plan), convert it to OKLCH, and place it on the nearest step. Build the others by moving L and letting C follow the gamut.
- Hue may drift a few degrees along the ramp if the ends look wrong: blues look better shifting slightly toward violet as they darken, yellows toward orange. More than 10 degrees and it is two colours.
- The step used for text and for the button fill must reach 4.5:1 against the ground. In light mode that means L of about 52% or lower for most hues; a mid-tone accent at 60% to 70% (most "brand blues" straight from a logo) fails as text and as a white-label button.
- A second accent is rarely needed. If the product truly has two brand colours, give one the action role and keep the other for surfaces or illustration under about 10% of any screen.

## 4. From ramp to roles

| Role | Light | Dark |
| --- | --- | --- |
| `--bg` | neutral 50 | neutral 950 |
| `--surface` | neutral 0 | neutral 900 |
| `--sunken` | neutral 100 | neutral 1000 |
| `--ink` | neutral 900 | neutral 100 |
| `--ink-2` | neutral 700 | neutral 300 |
| `--ink-3` | neutral 600 | neutral 400 |
| `--line` | neutral 200 | neutral 800 |
| `--line-strong` | neutral 500 | neutral 500 |
| `--accent` | accent 600 | accent 400 |
| `--accent-hover` | accent 700 | accent 300 |
| `--accent-ink` | neutral 0 | neutral 1000 |
| `--accent-soft` | accent 100 | accent 900 |
| `--link` | accent 600 | accent 300 |
| `--focus` | accent 500 | accent 300 |

How much of each: in a restrained system the neutrals are 90% or more of any screen and the accent under 5% to 10%. A committed or drenched system (a full colour ground) moves the colour into `--bg` itself and then keeps the accent even rarer. Which posture to take is a design decision made in `ui-craft`; the token structure is the same either way.

## 5. State colours

| State | Hue | Text step on light | Text step on dark | Soft ground, light | Soft ground, dark |
| --- | --- | --- | --- | --- | --- |
| ok | 150 | `oklch(44% 0.11 152)` | `oklch(78% 0.13 152)` | `oklch(93% 0.04 152)` | `oklch(26% 0.04 152)` |
| warn | 72 to 85 | `oklch(47% 0.10 72)` | `oklch(82% 0.12 82)` | `oklch(93% 0.05 85)` | `oklch(27% 0.04 80)` |
| err | 25 | `oklch(48% 0.17 27)` | `oklch(73% 0.15 25)` | `oklch(93% 0.03 25)` | `oklch(26% 0.06 25)` |

- Warning text is a dark amber-brown, not yellow: yellow cannot reach 4.5:1 on a light ground. The yellow lives in the soft ground and the icon.
- Shift the state hues a few degrees toward the neutral's temperature so they sit in the palette, but keep them recognisable: green between 140 and 165, red between 20 and 35.
- When the brand colour is red, green or amber, the state loses its meaning by colour alone. Move the state hue away (an orange-red error beside a crimson brand), and rely on icon and wording, which the rule "colour is never the only signal" requires anyway.
- On a drenched ground the same applies with more force: an error on a red page is a paler tone with an icon and a sentence.

## 6. Contrast targets

| Pair | Minimum | Why |
| --- | --- | --- |
| `--ink` on `--bg`, `--surface` | 7:1 | body text is read at length |
| `--ink-2`, `--ink-3`, `--link` on every surface they appear on | 4.5:1 | WCAG AA for text |
| `--accent-ink` on `--accent` and `--accent-hover` | 4.5:1 | button labels |
| `--ok`, `--warn`, `--err` on `--bg` | 4.5:1 | state text |
| `--ink` on `--accent-soft` and the `-soft` states | 4.5:1 | selected rows, notices |
| `--line-strong`, `--focus`, `--accent` against `--bg`, `--surface` | 3:1 | edges and controls that must be found |
| text at 24px and up, or 19px bold | 3:1 | large text |
| `--line` | none | decorative; often about 1.3:1 |

A quick estimate before running the script: from a near-white or near-black ground, a difference of about 45 points of L gives roughly 4.5:1, and about 33 points gives roughly 3:1. It is only an estimate (it drifts on mid-tone and saturated grounds), so run `scripts/contrast.mjs` on the file and trust the number.

Placeholders count as text: use `--ink-3`, not a lighter grey. Disabled controls are exempt from the ratio, but must still be visibly present.

## 7. Deriving dark mode

Dark mode is the same system designed a second time. Only semantic values change.

| Aspect | Light | Dark | The mistake to avoid |
| --- | --- | --- | --- |
| Ground | L 96% to 98% | L 15% to 20%, tinted | pure black: it smears on OLED scrolling and makes every edge harsh |
| Depth | a raised surface is lighter than the ground, or casts a shadow | a raised surface is lighter than the ground: bg 17%, surface 21%, popover 25% | inverting the light order, so cards end up darker than the page |
| Ink | L 20% to 24% | L 90% to 94% | pure white text: it glows and tires the eye; 16:1 is plenty |
| Quiet ink | L 46% to 50% | L 68% to 72% | reusing the light value, which lands near 3:1 |
| Hairline | L 86% to 89% | L 28% to 30% | lines brighter than the surface step above them |
| Accent | L 40% to 52%, high chroma | L 70% to 80%, chroma cut by a quarter to a third | the light accent on dark: either too dim to read or neon |
| Label on accent | near-white | near-black | white text on a light accent |
| Soft tints | L 92% to 94%, C 0.03 to 0.05 | L 26% to 30%, C 0.04 to 0.06 | pastel tints on dark, which read as stickers |
| Shadows | tinted, soft | a 1px ring in `--line`, real shadow under dialogs only | relying on shadows nobody can see |
| Hue | fixed | the same hue | a blue brand turning teal at night |
| Images | as shot | consider `filter: brightness(0.9)` on photographs; give transparent logos and diagrams a light plate or a dark variant | black line art vanishing into the ground |

Check dark mode on the surfaces that fail first: placeholder text, disabled controls, the selected row, text inside a state notice, charts, and focus rings on the accent.

Choose the default mode from where the product is used: a monitoring wall, a media app or an editor used at night is dark first; a shop, a form, a document or anything read in daylight is light first. "Developer product" is not a reason for dark.

## 8. The mode switch

The pattern in `assets/tokens.css`:

```css
:root { color-scheme: light dark; /* light values */ }

@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) { /* dark values */ }
}
:root:where([data-theme="dark"]) { /* the same dark values */ }

:root:where([data-theme="light"]) { color-scheme: light; }
:root:where([data-theme="dark"]) { color-scheme: dark; }
```

- With no attribute the page follows the operating system. `data-theme="light"` or `"dark"` on `<html>` pins a mode. That gives a three-state control (system, light, dark) with no JavaScript needed for the default.
- The dark values appear twice because CSS cannot share a declaration block between a media query and a selector. Keep the two blocks identical; `contrast.mjs` reads both and reports them once when they match, so a second "dark" section in its output means they have diverged.
- `:where()` gives the dark selectors the weight of a plain `:root`. Without it they outrank `:root`, and a theme file loaded later would lose to the base file's dark block whenever the OS is in dark mode.
- `color-scheme` makes the browser draw form controls, scrollbars and the canvas behind the page in the right mode. Without it a dark page gets white scrollbars and a white flash on load.

To remember a visitor's choice without a flash of the wrong mode, set the attribute before the first paint, in a blocking script in `<head>`:

```html
<script>
  try {
    const t = localStorage.getItem('theme');           // "light", "dark" or nothing
    if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t;
  } catch (e) {}
</script>
```

```js
// the control: 'system' removes the attribute and the stored value
function setTheme(mode) {
  const root = document.documentElement;
  if (mode === 'system') { delete root.dataset.theme; try { localStorage.removeItem('theme'); } catch (e) {} }
  else { root.dataset.theme = mode; try { localStorage.setItem('theme', mode); } catch (e) {} }
}
```

Also set the browser chrome colour per mode, using literal values because a meta tag cannot read a custom property:

```html
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#f3f6f8">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0f1318">
```

When the mode changes, switch instantly. A transition on every colour at once is slow and makes text unreadable halfway through.

## 9. Making a theme

A theme is a file that sets semantic tokens and nothing else. The eight in `assets/themes/` show the shape.

What a theme sets: the twenty colour tokens, the three shadows, the three font roles with `--weight-head` and `--tracking-head`, and the three radii. What it leaves alone: the type scale, the spacing scale, motion, layout and z-index, which belong to the density of the product and not to its look. A theme never introduces a new name.

One mode or two: a theme with one mode declares everything on a plain `:root` and looks the same whatever the OS setting. A theme with two modes repeats the base file's three-block pattern. A drenched theme (a yellow or deep red ground) is usually one mode; forcing a "dark version" of it produces a different theme.

Steps:

1. Copy the nearest existing theme. Write the header first: one line on the look, what it suits, the mode, the colour posture, the type. If you cannot write what it suits, it is a recolouring, not a theme.
2. Set the ground: hue, then L and C for `--bg`. Derive `--surface` (2 to 5 points of L toward the light in light mode, toward lighter in dark mode) and `--sunken` (3 to 5 points the other way).
3. Set the inks from the ground: `--ink` 70 or more points of L away, `--ink-2` about 55, `--ink-3` about 47. Give them the ground's hue or its neighbour, with a little more chroma than the ground.
4. Set the accent and its label. Check the hue's chroma limit in the table in section 1. Set `--accent-hover` 4 to 5 points of L further from the label colour.
5. Set lines, focus, link, then the six state tokens, re-tinted toward the theme.
6. Choose the faces, each with the Vietnamese subset if the product needs it, and write the stylesheet address in a `Load:` comment. Set the radii to one character from `scales.md`.
7. Run `node scripts/contrast.mjs themes/<name>.css --stamp` until every pair passes and nothing is clipped. Add `--base tokens.css` only for a partial theme that leaves some colour tokens to the base.
8. Open `assets/theme-preview.html?theme=<name>` and look. Add the theme to the `<select>` and the `FONTS` map in that page.

Signs a theme is one of the defaults a model reaches for, rather than a design: cream ground with a serif and a clay or terracotta accent; near-black ground with one neon accent; white ground with an indigo or violet accent and large soft shadows. Move at least the hue of the ground and the accent away from those before calling it distinct.

## 10. Wide gamut and old targets

- Display P3 screens can show more chroma than sRGB. If the brand benefits, add it as an enhancement, never as the base: keep the sRGB value in the main block and override inside `@media (color-gamut: p3) { :root { --accent: oklch(52% 0.24 262); } }`. Contrast is computed on the sRGB value.
- `oklch()` works in every current browser (since 2023). For HTML email, PDF renderers or a legacy webview, write hex: `contrast.mjs --pair` prints the hex for any OKLCH value, and the theme files carry each hex in a comment.
- `color-mix(in oklch, var(--accent) 12%, var(--surface))` is useful for one-off tints, but a mixed colour has no fixed contrast. If text will sit on it, compute the result once and store it as a token.
