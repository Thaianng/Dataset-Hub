# Themes: fifty ready materials

`references/themes/` holds fifty theme files, each a complete material for a page: palette in OKLCH, typefaces with their settings, surfaces, controls, motion, voice, the mistakes that theme invites, and a block of CSS that makes it recognisable. Each has a picture beside it (`<slug>.jpg`: the first screen and one lower screen of a finished page in that theme). They come unmodified from the Hallmark project (MIT, `references/themes/LICENSE`).

A theme is a material, not a plan. It never says what a page contains or in what order, so two briefs in one theme still make two different pages. The idea, the sections and the signature moment come from this skill's plan; the theme supplies what they are made of.

## Contents

1. When to use a theme
2. Picking one
3. Applying it
4. Vietnamese text
5. What a theme may not decide
6. The fifty

## 1. When to use a theme

- The project has no design system and the brief does not pin a look. A theme then replaces the Palette and Type lines of the plan with choices that were drawn and tested together.
- The user asks for a named theme, or for "something like" a look that a theme matches.
- Not when a `DESIGN.md`, token file or existing screens exist: the project's own look is inherited. Not for product UI inside an existing app.

A theme is one of two routes to the same plan lines. The other is composing a palette (`colour.md`) and a pairing (`type-library.md`) for the subject. Take the theme when one fits the subject well; compose when none does. Do not force a subject into a theme because it is there.

## 2. Picking one

```bash
node scripts/theme-pick.mjs "coffee roaster, small batch, craft, warm"       # top five
node scripts/theme-pick.mjs "bank reconciliation, fintech" --paper=dark --n=3
node scripts/theme-pick.mjs --list                                            # all fifty, one line each
```

- The keywords are English. For a Vietnamese brief, describe the subject in a few English nouns first.
- The script shortlists; it does not decide. Open the top two or three pictures with the Read tool and choose the one whose material suits the subject, then read exactly one theme file in full. Reading several blends them, and a blend of themes is the generic page again.
- Choose against the obvious. If the top match is the look every competitor has (dark with one neon accent for a developer tool, cream with a serif for a craft brand), look at the second and third.
- A user who names a theme gets that theme.
- Look at the picture for palette balance, type voice and surfaces only. Never copy its layout: the picture already used that composition.

State the choice in the plan: `Theme  kiln (dials: <the options chosen from its table>)`. Most themes list two or three dials (a colourway, a surface, a texture); pick each on purpose and write them down.

## 3. Applying it

1. Paste `references/themes/base.css` (the shared space, type, time and canvas tokens the themes assume), then the theme's `:root` block, unchanged. Add the font link from its Build hint.
2. Build the page with this skill's plan, `compositions.md` for section skeletons and `motion-craft` for movement. The theme's Type, Surfaces, Controls, Motion and Do-nots sections are rules for this page; follow them where they are stricter than this skill's defaults.
3. Where a theme and this skill disagree on a number, the theme wins for material (colour, face, weight, tracking, radius, rules, shadow, easing) and this skill wins for structure (the floor, the canvas, section composition, the wow budget, the still state).
4. Themes cite a few files from their home project. Read them as: `layout.md` section 5 means the compositions in `compositions.md`; `texture.md` is shipped at `references/themes/texture.md` (read it only when the theme calls for a texture); a number in brackets such as (83) is a rule number there and can be ignored; "the stamp" means the dial line in the plan.
5. If the project uses this kit's token names (`page-templates/assets/base.css`), map instead of renaming the theme:

| Theme token | Kit token |
| --- | --- |
| `--color-paper`, `--color-paper-2`, `--color-paper-3` | `--bg`, `--surface`, `--sunken` |
| `--color-ink`, `--color-ink-2`, `--color-muted` | `--ink`, `--ink-2`, `--ink-3` |
| `--color-rule` | `--line` |
| `--color-accent`, `--color-accent-ink`, `--color-focus` | `--accent`, `--accent-ink`, `--focus` |
| `--font-display`, `--font-body` | the same names |
| `--display-weight`, `--tracking-display` | `--weight-head`, `--tracking-head` |
| `--radius-card` | `--radius-m` |

6. Compute contrast for the text pairs you actually use; `design-tokens/scripts/contrast.mjs --pair "<text colour>" "<ground colour>"` accepts the themes' `oklch()` values directly. The themes were checked on their own pages, not on yours, and a swap of dial or face can move a pair under 4.5:1.

## 4. Vietnamese text

Nineteen of the fifty use only faces that cover Vietnamese. The other thirty-one have at least one face that does not, and the browser would draw every marked vowel in a fallback font. `references/themes/vietnamese.json` records, per theme, which faces fail and the closest face that covers; `theme-pick.mjs` prints the same line. Checked against the Google Fonts API on 2026-11-17; faces served from Fontshare are treated as not covering.

- For a Vietnamese page, prefer a theme marked `yes` below when two fit equally.
- When using a theme that needs a swap, replace the face in `--font-display` or `--font-body` and in the font link, keep the theme's weight and tracking as the starting point, then look at a real headline: a swapped face is usually a little wider or narrower and may need the tracking loosened by 0.005 to 0.01em.
- Say in the handover which face was swapped. The page is then close to the theme, not identical to its picture.
- Keep display line-height at 1.1 or more whatever the theme says, and give a fitted or poster line `padding-top: 0.12em`, so stacked marks are not cut.
- Confirm any other face with `node scripts/font-coverage.mjs "<Family>"`.

## 5. What a theme may not decide

- The content, the order of sections, the hero's composition, and the signature moment.
- Facts. A theme's sample words and figures in its picture belong to that picture.
- The floor. No theme waives contrast, focus, reduced motion, semantic markup or the no-overflow rule.
- More than its own page: one theme per page, and one per site unless the user asks for a contrast between areas.

## 6. The fifty

Sorted by genre. "Good for" shows the first few routing keywords; the theme file has the full list. The last column is the Vietnamese status.

| Theme | Genre | Paper | Display face | Good for | Vietnamese |
| --- | --- | --- | --- | --- | --- |
| `bloom` | atmospheric | light | Ranade | generative, ai creative, music, song, video | swap Hanken Grotesk for Ranade, Noto Serif Display for Gambarino |
| `darkroom` | atmospheric | dark | Sofia Sans Extra Condensed | photographer, photography, film, analogue, darkroom | swap Saira Extra Condensed for Sofia Sans Extra Condensed |
| `kiln` | atmospheric | dark | Boska | kiln, ceramics, pottery, firing, glaze | swap Playfair Display for Boska |
| `lumen` | atmospheric | dark | Instrument Serif | inference, model, llm, ai tool, agent | swap Noto Serif Display for Instrument Serif |
| `midnight` | atmospheric | dark | Mona Sans | render, 3d, animation, vfx, film | yes |
| `refract` | atmospheric | light | Funnel Display | pool, lido, swim, spa, hotel | swap Bricolage Grotesque for Funnel Display, Hanken Grotesk for Funnel Sans |
| `ribbon` | atmospheric | light | Instrument Sans | sleep, sound, soundscape, audio, night | swap Geist for Instrument Sans, Be Vietnam Pro for Figtree |
| `spore` | atmospheric | dark | Young Serif | grower, mushroom, fungi, farm, food | swap Fraunces for Young Serif, Geist for Instrument Sans |
| `terminal` | atmospheric | dark | Martian Mono | cli, terminal, shell, command-line, tui | swap JetBrains Mono for Martian Mono |
| `almanac` | editorial | mid | Hanken Grotesk | almanac, yearbook, field guide, reference, handbook | yes |
| `atelier` | editorial | light | Sentient | fashion, atelier, couture, fragrance, gallery | swap Literata for Sentient |
| `broadside` | editorial | light | Six Caps | auction, sale, market, fair, event | swap League Gothic for Six Caps |
| `brutal` | editorial | light | Libre Franklin | brutalist, raw, bold, high-contrast, statement | yes |
| `carnival` | editorial | light | Big Shoulders Display | record label, podcast, comedy, indie, zine | swap Be Vietnam Pro for Golos Text |
| `editorial` | editorial | light | Bricolage Grotesque | magazine, editorial, feature, culture, fashion | yes |
| `formwork` | editorial | mid | Oswald | construction, concrete, skatepark, contractor, civil | yes |
| `garden` | editorial | light | Vollkorn | farm, apiary, honey, cidery, orchard | yes |
| `grid` | editorial | light | Radio Canada Big | identity, brand system, wayfinding, signage, design studio | swap Radio Canada for Radio Canada Big |
| `hedgerow` | editorial | dark | Prata | distillery, gin, brewery, forager, botanicals | yes |
| `ink` | editorial | light | Epilogue | library, lending, community, civic, notice board | yes |
| `loom` | editorial | light | Libre Caslon Display | weaving, textile, linen, wool, weaving studio | swap Cormorant Garamond for Libre Caslon Display, Geist Mono for DM Mono |
| `manifesto` | editorial | dark | Anton | manifesto, statement, declaration, principles, beliefs | yes |
| `newsprint` | editorial | light | Zilla Slab | newspaper, broadsheet, journalism, publication, magazine | swap Montagu Slab for Zilla Slab |
| `riso` | editorial | light | Cabinet Grotesk | risograph, riso, print studio, print fair, zine | swap Bricolage Grotesque for Cabinet Grotesk |
| `solstice` | editorial | light | Yeseva One | farm, orchard, cider, perry, winery | yes |
| `specimen` | editorial | light | Bodoni Moda | typography, type specimen, foundry, letterform, portfolio | swap Libre Bodoni for Bodoni Moda |
| `sport` | editorial | light | Saira Condensed | running, marathon, race, training, fitness | swap Hanken Grotesk for Albert Sans |
| `studio` | editorial | light | Hedvig Letters Serif | design studio, creative studio, branding, brand identity, art direction | swap Source Serif 4 for Hedvig Letters Serif, Saira Extra Condensed for Sofia Sans Extra Condensed |
| `vellum` | editorial | light | Grenze Gotisch | roastery, coffee, bakery, wine, cellar | yes |
| `blueprint` | modern-minimal | mid | Chakra Petch | architecture, architect, engineering, construction, structural | yes |
| `cobalt` | modern-minimal | light | Familjen Grotesk | api, sdk, cli, dev tool, developer platform | yes |
| `console` | modern-minimal | dark | Host Grotesk | lab, laboratory, protocol, experiment, notebook | swap Hanken Grotesk for Host Grotesk, JetBrains Mono for Atkinson Hyperlegible Mono |
| `coral` | modern-minimal | light | General Sans | saas, platform, billing, payments, invoicing | swap Hanken Grotesk for General Sans |
| `dose` | modern-minimal | light | Schibsted Grotesk | health, medication, pharmacy, care, carer | swap Hanken Grotesk for Schibsted Grotesk, Geist for Instrument Sans, Geist Mono for DM Mono |
| `dusk` | modern-minimal | dark | Wix Madefor Display | treasury, banking, fintech, payments, reconciliation | yes |
| `furrow` | modern-minimal | light | Red Hat Display | farm, agriculture, land, field, livestock | swap Mona Sans for Red Hat Display, Mona Sans for Red Hat Text, JetBrains Mono for Red Hat Mono |
| `rim` | modern-minimal | dark | Switzer | space, satellite, earth observation, orbit, imagery | swap Inter Tight for Switzer |
| `terrazzo` | modern-minimal | light | Syne | materials, library, architects, samples, catalogue | swap Unbounded for Syne |
| `ultraviolet` | modern-minimal | light | Outfit | music, audio, stems, remix, dj | swap Lexend for Outfit |
| `vantage` | modern-minimal | dark | Geologica | lidar, scan, survey, mapping, 3d | yes |
| `wayfind` | modern-minimal | light | Chivo Mono | transit, metro, rail, station, wayfinding | yes |
| `arcade` | playful | dark | Silkscreen and Bungee | game, indie, game studio, launch party, demo night | swap Tiny5 for Silkscreen |
| `halftone` | playful | light | Ultra | drinks, soda, food brand, print shop, zine | swap Alfa Slab One for Ultra |
| `hum` | playful | light | Chillax | daily, habit, streak, practice, learning | swap Lexend for Chillax |
| `overprint` | playful | light | Anybody | venue, gigs, live music, festival, music | yes |
| `pasteup` | playful | mid | League Gothic | zine, fair, market, festival, print fair | yes |
| `piste` | playful | light | Barlow Condensed | ski, mountain, resort, snow, winter | yes |
| `squeeze` | playful | mid | Gabarito | fruit, food box, grocer, market, delivery | swap Lexend for Gabarito |
| `sticker` | playful | light | Bowlby One SC | stickers, print, merch, shop, maker | swap Dela Gothic One for Bowlby One SC, Hanken Grotesk for Sofia Sans |
| `werkstatt` | playful | mid | Jost | school, programme, workshop, maker, course | swap League Spartan for Jost, Hanken Grotesk for Karla |
