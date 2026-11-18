# Colour

Colour does three jobs on a screen: it sets the ground everything sits on, it ranks things (what is primary, what is quiet), and it signals state. Decide how much colour the page carries before deciding which colours. Most generated palettes fail on the first decision: they pick five pleasant swatches and scatter them.

This file covers choosing and using colour for one design. For the token structure, ramps and theme files, use `design-tokens`.

## Contents

1. Decide the posture first
2. Light or dark
3. Finding the hue
4. Building the palette
5. Tinted neutrals
6. Using the accent
7. Contrast
8. State colours
9. Dark mode pitfalls
10. Text on images and coloured grounds
11. Colour in charts
12. Checks

## 1. Decide the posture first

Posture is how much of the surface colour owns. Name it in the plan.

| Posture | What it means | Suits |
| --- | --- | --- |
| Restrained | Tinted neutrals carry the page; one accent covers under about 5% of any screen | Product UI, docs, forms; a marketing page only when the brief asks for quiet |
| Committed | One colour carries 30 to 60% of the surface as a tinted or saturated ground; the accent is still a signal | Consumer brands, food, community, anything with warmth |
| Full palette | Three or four named colours, each with a job and a share | Editorial, festivals, children's products, data-rich pages |
| Drenched | The ground is the colour; ink and lines derive from it | Campaigns, events, luxury, a single bold landing page |

A pale ground with one timid accent is the default, not restraint. Restraint still asks colour to do real work: a tinted ground, a coloured navigation rail, state colours, a confident primary action. If the brief allows a bolder posture on a marketing page, take it; colour that owns a whole region reads as designed, while small accents sprinkled on neutral read as a template.

## 2. Light or dark

Choose from the scene of use, in one sentence: who is looking, where, in what light. A warehouse tablet in daylight is light. A monitoring wall in a dim room is dark. A restaurant people look up in the evening can be dark. "Developer tool" or "premium" is not a scene.

Ship both modes only when the product needs both (most apps and docs do; most marketing pages do not). Two modes means two designs to verify, not one design and a filter.

## 3. Finding the hue

Take the hue from the subject, not the category.

- The product or its packaging, the building, the uniform, the tool's own material.
- The subject's printed matter and signs: tickets, labels, timetables, book cloth, tiles, maps.
- The dominant colour in the real photographs the page will use. Sample it, then move it toward usable lightness.
- An existing brand colour, which always wins.

Then check it against the reflexes: blue for finance and software, green for health and money, purple for AI, orange for energy, cream and clay for anything warm. If the hue is the category's reflex, look for the second most characteristic colour of the subject instead.

Avoid the violet band (roughly 270 to 320 degrees of hue) unless the brand owns it; it is the signature of unbriefed generated UI.

## 4. Building the palette

Work in OKLCH: `oklch(L C H)`, where L is perceived lightness from 0 to 100%, C is chroma (0 grey, around 0.2 vivid), and H is the hue angle. Its advantage is that equal lightness values look equally light across hues, so a ramp made by stepping L is even, and two colours at the same L have predictable contrast against a third. Hex and HSL do not behave this way: HSL yellow and blue at "50% lightness" differ enormously.

A complete working palette has few parts:

| Role | Light page | Dark page |
| --- | --- | --- |
| Ground | L 94 to 98%, C 0.004 to 0.02 | L 14 to 20%, C 0.008 to 0.025 |
| Surface (panels, inputs) | a step lighter than the ground | a step lighter than the ground |
| Sunken (bands, wells, code) | a step darker than the ground | a step darker than the ground |
| Ink | L 18 to 26%, C 0.01 to 0.04 | L 90 to 95%, C 0.005 to 0.02 |
| Secondary ink | L 38 to 42% | L 78 to 82% |
| Quiet ink (captions) | L 46 to 50% | L 68 to 72% |
| Hairline | L 86 to 90% | L 26 to 32% |
| Strong line (input edges) | L 58 to 62% | L 52 to 58% |
| Accent | L 38 to 55%, C 0.08 to 0.2 | L 68 to 82%, C 0.08 to 0.14 |
| Accent ink (text on the accent) | near-white or near-black, whichever gives 4.5:1 | the opposite end |

Steps to build one:

1. Fix the accent hue and the ground hue (often the same hue, or neighbours).
2. Set ground, surface and sunken as three lightness steps about 2 to 4% apart, with low chroma.
3. Set the three inks by lightness as in the table and check each against ground, surface and sunken.
4. Set the accent's lightness so that its text pair passes 4.5:1 and the accent itself has 3:1 against the ground. Mid-lightness accents (L 58 to 68%) often cannot satisfy both; move the accent darker (light pages) or lighter (dark pages), or keep the bright colour as a decorative fill and use a darker step for buttons and links.
5. Add state colours only if the screen shows states (section 8).
6. Write the palette in the plan as named hex values with roles, so anyone can read it.

Limits worth knowing:

- Not every OKLCH triple exists on a screen. High chroma at very high or very low lightness, and at teal and yellow hues, falls outside sRGB and gets clipped. Reduce chroma toward the ends of a ramp; this also looks better.
- Pure `#000` and `#fff` are rarely right for text and ground on a page with a colour identity. A pure white surface is fine in a product UI.
- Define colours as opaque values. Alpha is for overlays and shadows; a text colour defined as "black at 60%" changes contrast with whatever is behind it.
- Limit gradients to two or three stops within one hue family, and use them for a purpose (a scrim under text on a photograph, a fade at a scroll edge).

## 5. Tinted neutrals

Greys with a trace of the accent's hue make the palette feel like one thing. Greys with zero chroma beside a coloured accent look pasted in.

- Chroma of 0.004 to 0.02 is enough. More and the grey stops being neutral.
- Tint toward the accent hue, or toward its warm or cool neighbour for a deliberate temperature (cool greys under a warm accent can work; decide it, do not inherit it).
- Keep the tint through the whole ramp, reducing it near white and black.
- Shadows take the tint too: a shadow in the ground's hue at low lightness, not neutral black.
- Neutral grey is still valid where the content is the colour (a photo portfolio, a design tool, a data-heavy dashboard).

```css
:root {
  --bg: oklch(97% 0.008 235);
  --ink: oklch(23% 0.03 245);
  --line: oklch(88% 0.012 235);
  --shadow: 0 8px 20px -6px oklch(22% 0.03 235 / 0.14);
}
```

## 6. Using the accent

The accent is a signal. It marks, in order of priority: the primary action, the current selection (active nav item, selected row), focus, links, and the one data series or word a screen argues from.

- Under the restrained posture, count its footprint at 1280x800: filled buttons, coloured headings, bands. Past about 5% it stops meaning "act here".
- One filled accent button per view. Secondary actions are outlined or plain text.
- Never spend the action colour on decoration (icon tiles, borders, background shapes). If decoration needs colour, give it a second role with its own name.
- Hover and pressed states are a lightness step of the same hue, not a new colour.
- Always define the accent with its text pair, and use them together.
- A second accent needs a job the first cannot do (a category, a second data series). "For variety" is not a job.

## 7. Contrast

| Content | Minimum (WCAG 2 AA) | Aim for |
| --- | --- | --- |
| Body text, placeholder text | 4.5:1 | 7:1 |
| Large text (24px, or 18.7px bold and up) | 3:1 | 4.5:1 |
| Icons that carry meaning, input borders, focus rings, chart marks | 3:1 against what they touch | |
| Disabled controls, pure decoration, logos | exempt | still legible |

- Compute it. Eyes adapt and are wrong, especially for mid-greys on tinted grounds. The `design-tokens` skill ships `scripts/contrast.mjs`, which reads a token file or a single pair in hex or OKLCH.
- Check every ground a text colour lands on: quiet ink that passes on the page often fails on the sunken band or a selected row.
- Check states too: hover, selected, disabled, error, and text over images.
- Button text within a few points of lightness of its fill is the commonest hard failure: white on a mid-tone accent.
- Placeholder text is text and needs 4.5:1; if that looks too strong, the field probably needs a visible label instead.
- A quick estimate in OKLCH, measured from a near-white or near-black ground: a lightness difference of about 45 points lands near 4.5:1, and about 33 points near 3:1. Between two mid-tones the same difference gives much less. It is an estimate for picking a starting value; confirm with the script.

## 8. State colours

- Success, warning, error and information each need two steps: a strong one that works as text or an icon on the ground, and a soft one that works as a tinted background under normal ink.
- Keep conventional hues (green, amber, red, blue) unless the domain has its own; people read them without thinking.
- State is never colour alone: add a word, an icon, or a shape. About one in twelve men cannot tell red from green.
- Keep the accent away from state hues where possible. When they are neighbours (a red brand, an amber accent), say so in the design notes and make states carry an icon and text every time.
- Destructive actions are red only at the moment of confirmation; a red button at rest on every row is noise.

## 9. Dark mode pitfalls

Dark mode is a second design of the same system. Flipping the lightness of every colour produces a page that glares, loses its depth, and fails contrast in new places.

| Pitfall | Fix |
| --- | --- |
| Pure black ground, pure white text | Ground L 14 to 20% with a tint; ink L 90 to 95%. Pure extremes smear on OLED and tire the eye |
| Depth by shadow | Shadows are invisible on dark. Raised surfaces get lighter: about 3 to 4 points of L per level. A card darker than its ground reads as a hole |
| Light-mode accent reused | Saturated mid-tones glare on dark. Raise L by 15 to 30 points, cut chroma by 0.02 to 0.06, keep the hue |
| Hairlines vanish | Lines at L 26 to 32%, checked against the raised surface as well as the ground |
| Borders doing the work of shadows, everywhere | One inset ring (`box-shadow: inset 0 0 0 1px var(--line)`) on raised surfaces only |
| Text looks bolder | Light on dark gains weight. Drop body weight slightly if the family allows (400 to 350), or add a little line-height |
| Coloured headings and many tints | Keep headings in ink; colour variety that worked on light fragments on dark |
| Soft state tints washed out or neon | Dark tints at L 24 to 30% with modest chroma, normal ink on top |
| Images glare | Do not invert or dim photographs with filters. Choose images that hold up, or set a bright image inside a slightly raised frame |
| Glow as elevation | A coloured zero-offset glow is decoration. Use lightness |
| Flash of the wrong mode on load | Set the mode from storage in a tiny inline script in `head` before first paint; add `color-scheme` so form controls and scrollbars follow |
| Only the default mode verified | Run the contrast check on both blocks and take screenshots in both |

Hue does not move between modes. Lightness and chroma do.

## 10. Text on images and coloured grounds

- Put text on the calmest part of a photograph, over a scrim made from the page's ink (a gradient from 35 to 65% opacity on the text side only), and check 4.5:1 against the lightest pixel under the text. A solid plate is the alternative.
- White centred text over a busy image fails somewhere on every screen size. Check the phone crop.
- On a coloured surface, secondary text is a lighter or darker step of that surface's hue, not grey.
- A dark band inside a light page must swap its text colour in the same rule that sets the background, or it will ship unreadable.

## 11. Colour in charts

- One series carries the accent; the others are neutral. If every series is loud, nothing is said.
- Several series: steps of lightness on one hue, in a fixed order, before reaching for more hues.
- Labels, values and axes stay in ink. Identify a series with a swatch beside its label, not by colouring the words.
- Gridlines are hairlines, three to five of them, solid.
- Never encode a difference in hue alone; add a label, a pattern or a shape.

## 12. Checks

- Is the posture named, and does the rendered page match it?
- Can every colour on screen be traced to a role? Any stray hex is a defect.
- Does the eye land on the primary action first? If not, the accent is overspent or underpowered.
- Were contrast ratios computed for every text and ground pair, in every mode and state?
- In greyscale (desaturate a screenshot), is the hierarchy still visible?
- With the accent hidden, is the page still usable? With only the accent visible, does it show what matters?
- Does the palette survive the empty state, the error state and a dense table?
- Could this palette have been guessed from the category alone?
