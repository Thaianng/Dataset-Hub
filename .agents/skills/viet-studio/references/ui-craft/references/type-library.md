# Type library

Eighteen pairings with their settings, every one covering the full Vietnamese alphabet. `assets/type-specimen.html` renders them all on a Vietnamese headline with the exact values below; open it before choosing (add `?only=<id>` to see one at full width). Coverage was checked against the Google Fonts catalogue in November 2026; re-check any face with `scripts/font-coverage.mjs`.

Read `typography.md` for how type works. This file is the shelf: what to pick, and the numbers that make it sit calmly.

## Contents

1. Choosing from the shelf
2. The numbers that make a page calm
3. The pairings
4. Settings by class of face
5. Vietnamese coverage: safe faces and traps
6. Loading
7. Checks

## 1. Choosing from the shelf

1. Start from the subject, not from taste: what is the thing made of, who reads the page, in what mood. Find two rows in section 3 whose "Suits" column fits, from two different classes.
2. Open the specimen with the page's own headline in mind. Take the one whose letterforms look like the subject (a kiln wants the Didone; a workshop wants the grotesque with ink traps).
3. One pairing per page. The label face is the text face or the mono, never a third voice.
4. If this project's last page used the same pairing and nothing ties the two pages together, take the other candidate. A shelf of eighteen still converges if the first row always wins.
5. A face outside this shelf is welcome when the subject calls for it. Run `node scripts/font-coverage.mjs "<Family>"` first if the page has any Vietnamese, then set it with the numbers for its class in section 4.

## 2. The numbers that make a page calm

A page is easy on the eye when few things compete. These numbers come from measuring pages that read as composed (the fifty Hallmark themes, the Taste layout tokens, current curated galleries); they are defaults to start from, and the brief wins where it differs.

**Size carries the hierarchy; weight does not.** Display type sits at 300 to 600. Bold-and-big is the commonest reason a generated hero shouts. Weights of 700 to 900 belong to the classes where heaviness is the idea (poster condensed, heavy slab, Swiss heavy), and then only for the headline.

**A short scale with real jumps.** At 1440px and at 390px:

| Role | 1440 | 390 | Notes |
| --- | --- | --- | --- |
| `h1` | 72 to 96px | 38 to 44px | Two or three lines, 12 to 18 characters each |
| `h2` | 44 to 56px | 30 to 34px | Never under 40px on a wide marketing page |
| `h3` | 24 to 28px | 22 to 24px | |
| Lead | 18 to 20px | 17 to 18px | Weight 400, muted ink, 34 to 44 characters wide |
| Body | 16 to 17px | 16px | Leading 1.6 |
| Label | 13 to 14px | 13px | Sentence case, text face or mono |

Each level is at least 1.3 times the next. No more than four sizes on one screen; if a fifth appears, one of them is a mistake.

**One oversize element per page.** The memorable pages hold exactly one thing at 9 to 26rem: a single word, a numeral, a price, a wordmark in the closing band. Everything else stays on the scale above. Making every heading huge removes the contrast that made the one thing large. The `h1` is the oversize element only when it is one to three words.

```css
.oversize { font-size: clamp(6rem, 17vw, 15.5rem); line-height: 0.92; letter-spacing: -0.05em; }
```

**Tracking tightens and leading closes as size grows.**

| Size | Tracking | Leading (English) | Leading (Vietnamese) |
| --- | --- | --- | --- |
| 16 to 20px | 0 | 1.55 to 1.65 | 1.6 to 1.7 |
| 24 to 40px | -0.01 to -0.02em | 1.2 to 1.3 | 1.25 to 1.35 |
| 44 to 96px | -0.02 to -0.045em | 1.0 to 1.1 | 1.08 to 1.16 |
| Over 96px | -0.04 to -0.06em | 0.86 to 0.98 | 1.0 to 1.1, and check every stacked mark |

Never tighter than -0.045em on text that wraps, and never negative tracking under 20px.

**Two inks and one accent.** Ink for headings and anything that must be read, a muted ink (about 60 to 70% of the way from ground to ink) for the lead, captions and secondary text, and one accent that appears on the primary action and at most two other places per screen. A third text colour is a mistake nine times in ten.

**Shared edges.** Everything on a screen starts on one of two or three vertical lines. Large type carries side bearing, so a 90px headline looks indented against 16px text on the same edge; pull it out with `margin-left: -0.04em`. Where the browser supports it, `text-box: trim-both cap alphabetic` on a heading removes the half-leading so its cap height meets the top of the picture beside it.

**Room.** Sections are separated by 120 to 176px at 1440 (72 to 96px on a phone), and that gap is the same down the page. Inside a section, the head block sits 48 to 64px above its content. Tight inside a group, generous between groups: a 12px gap next to a 144px gap is what reads as rhythm.

**Quiet controls.** Buttons are 44 to 52px tall with 14 to 16px text at weight 500 or 600, in one radius used everywhere. Navigation text is 14 to 15px, muted until hovered. Nothing in the chrome is larger than the lead.

## 3. The pairings

Sizes are the `h1`. Labels in "tracked caps" are the two rows where capitals are part of the voice; everywhere else labels are sentence case.

| id | Display | Text | Labels | Headline setting | Suits |
| --- | --- | --- | --- | --- | --- |
| `didone-hush` | Noto Serif Display | Hanken Grotesk | text face | 300, `clamp(2.75rem,6.4vw,6rem)`, tracking -0.022em, leading 1.1 | quiet luxury, craft objects, wine, ceramics |
| `soft-oldstyle` | Fraunces | Be Vietnam Pro | text face | 340, `clamp(2.75rem,6.2vw,5.75rem)`, tracking -0.03em, leading 1.1, `"opsz" 144` | travel, hospitality, food with a story |
| `newsroom` | Newsreader | Newsreader | Geist Mono | 500, `clamp(2.5rem,5.6vw,5rem)`, tracking -0.025em, leading 1.1, `"opsz" 72` | journals, essays, research, local news |
| `garamond-atelier` | Cormorant Garamond | Manrope | text face, tracked caps | 400, `clamp(3rem,7vw,6.75rem)`, tracking -0.02em, leading 1.08 | fashion, perfume, galleries, weddings |
| `tight-grotesk` | Inter Tight | Inter Tight | text face | 600, `clamp(2.75rem,6vw,5.5rem)`, tracking -0.04em, leading 1.08 | software, fintech, tools, anything Swiss |
| `geist-dark` | Geist | Geist | Geist Mono | 500, `clamp(2.5rem,5.4vw,5rem)`, tracking -0.045em, leading 1.1 | developer tools, data, hardware, AI |
| `bricolage` | Bricolage Grotesque | Be Vietnam Pro | text face | 700, `clamp(2.75rem,6.4vw,6rem)`, tracking -0.035em, leading 1.08, `"opsz" 96, "wdth" 88` | roasters, studios, makers, friendly brands |
| `poster-condensed` | Anton | Barlow | text face, tracked caps | 400, `clamp(3.25rem,8.4vw,8rem)`, tracking 0.005em, leading 1.16, uppercase | events, campaigns, hot sauce, sport |
| `tall-gothic` | League Gothic | Archivo | text face, tracked caps | 400, `clamp(4rem,10.5vw,10rem)`, tracking 0.01em, leading 1.12, uppercase, `"wdth" 82` | auctions, zines, fairs, manifestos |
| `wide-stage` | Archivo | Archivo | text face, tracked caps | 800, `clamp(2rem,4.6vw,4.25rem)`, tracking 0.01em, leading 1.18, uppercase, `"wdth" 125` | music venues, nightlife, motorsport, launches |
| `slab-warm` | Montagu Slab | Hanken Grotesk | text face | 500, `clamp(2.5rem,5.6vw,5rem)`, tracking -0.025em, leading 1.12, `"opsz" 144` | cider, bakeries, farms, hardware shops |
| `mono-terminal` | JetBrains Mono | IBM Plex Sans | JetBrains Mono | 500, `clamp(2rem,4.2vw,3.75rem)`, tracking -0.03em, leading 1.18 | CLI tools, infra, security, hacker culture |
| `blackletter` | Grenze Gotisch | Literata | text face | 600, `clamp(2.75rem,6.2vw,5.75rem)`, tracking -0.01em, leading 1.1 | heritage food and drink, breweries, old trades |
| `rounded` | Lexend | Nunito | text face | 600, `clamp(2.5rem,5.4vw,4.75rem)`, tracking -0.035em, leading 1.14 | kids, learning, family apps, community |
| `swiss-heavy` | Hanken Grotesk | Hanken Grotesk | text face | 800, `clamp(3rem,7.4vw,7rem)`, tracking -0.05em, leading 1.04 | archives, museums, magazines, agencies |
| `heavy-slab` | Alfa Slab One | Bitter | text face | 400, `clamp(2.25rem,5vw,4.5rem)`, tracking 0, leading 1.2 | soda, snacks, street food, retro packaging |
| `viet-mono` | Xanh Mono | Be Vietnam Pro | Xanh Mono | 400, `clamp(2.25rem,4.8vw,4.25rem)`, tracking -0.04em, leading 1.16 | Vietnamese editorial, poetry, quiet studios |
| `display-wide` | Unbounded | Manrope | text face | 500, `clamp(2rem,4.2vw,3.75rem)`, tracking -0.035em, leading 1.2 | crypto, gaming, festivals, bold consumer tech |

Text settings for every row: body 16 to 17px at 400 with leading 1.6; lead 18 to 20px in muted ink; `h2` at about 0.6 of the `h1` size with the same tracking and 0.04 more leading; buttons in the text face at 500 or 600.

**Google Fonts links.** Each is the query for `https://fonts.googleapis.com/css2?<query>&display=swap`.

- `didone-hush`: `family=Noto+Serif+Display:ital,wght@0,300;0,400;1,300&family=Hanken+Grotesk:wght@400;500;600`
- `soft-oldstyle`: `family=Fraunces:ital,opsz,wght@0,9..144,300..600;1,9..144,300..600&family=Be+Vietnam+Pro:wght@400;500;600`
- `newsroom`: `family=Newsreader:ital,opsz,wght@0,6..72,400..700;1,6..72,400..700&family=Geist+Mono:wght@400;500`
- `garamond-atelier`: `family=Cormorant+Garamond:ital,wght@0,400;0,500;1,400&family=Manrope:wght@400;500;600`
- `tight-grotesk`: `family=Inter+Tight:wght@400;500;600;700`
- `geist-dark`: `family=Geist:wght@400;500;600&family=Geist+Mono:wght@400;500`
- `bricolage`: `family=Bricolage+Grotesque:opsz,wdth,wght@12..96,75..100,400..800&family=Be+Vietnam+Pro:wght@400;500;600`
- `poster-condensed`: `family=Anton&family=Barlow:wght@400;500;600`
- `tall-gothic`: `family=League+Gothic:wdth@75..100&family=Archivo:wght@400;500;600`
- `wide-stage`: `family=Archivo:wdth,wght@62..125,400..900`
- `slab-warm`: `family=Montagu+Slab:opsz,wght@16..144,300..700&family=Hanken+Grotesk:wght@400;500;600`
- `mono-terminal`: `family=JetBrains+Mono:wght@400;500;700&family=IBM+Plex+Sans:wght@400;500`
- `blackletter`: `family=Grenze+Gotisch:wght@400..800&family=Literata:opsz,wght@7..72,400..600`
- `rounded`: `family=Lexend:wght@400;500;600;700&family=Nunito:wght@400;600;700`
- `swiss-heavy`: `family=Hanken+Grotesk:wght@400;500;800`
- `heavy-slab`: `family=Alfa+Slab+One&family=Bitter:wght@400;500;600`
- `viet-mono`: `family=Xanh+Mono:ital@0;1&family=Be+Vietnam+Pro:wght@400;500`
- `display-wide`: `family=Unbounded:wght@400;500;700&family=Manrope:wght@400;500;600`

**As tokens.** Put the pairing in the token block and set headings from it, so a later change of face is one edit:

```css
:root {
  --font-display: "Noto Serif Display", "Times New Roman", serif;
  --font-text: "Hanken Grotesk", system-ui, "Segoe UI", Roboto, "Noto Sans", sans-serif;
  --display-weight: 300;
  --display-tracking: -0.022em;
  --display-leading: 1.1;
  --text-h1: clamp(2.75rem, 6.4vw, 6rem);
  --text-h2: clamp(2rem, 3.6vw, 3.5rem);
}
h1, h2 { font-family: var(--font-display); font-weight: var(--display-weight); letter-spacing: var(--display-tracking); text-wrap: balance; }
h1 { font-size: var(--text-h1); line-height: var(--display-leading); margin-left: -0.04em; }
h2 { font-size: var(--text-h2); line-height: calc(var(--display-leading) + 0.04); }
```

## 4. Settings by class of face

For a face that is not in the table, take the row for its class.

| Class | Weight | Tracking at 72px and up | Leading with Vietnamese | Case | Pairs with |
| --- | --- | --- | --- | --- | --- |
| Didone and display serif (Noto Serif Display, Playfair, Libre Bodoni, Prata) | 300 to 500 | -0.02 to -0.025em | 1.08 to 1.12 | Sentence | A plain grotesque at 400 |
| Old-style and soft serif (Fraunces, Newsreader, Cormorant Garamond, EB Garamond, Literata) | 340 to 500 | -0.02 to -0.03em | 1.08 to 1.12 | Sentence | Humanist sans, or itself for text |
| Neo-grotesque (Inter Tight, Geist, Hanken Grotesk, Manrope, Epilogue, Onest) | 500 to 600 | -0.035 to -0.045em | 1.08 to 1.1 | Sentence | Itself, plus a mono for labels |
| Characterful grotesque (Bricolage Grotesque, Familjen Grotesk, Mona Sans, Geologica) | 500 to 700 | -0.03 to -0.04em | 1.08 to 1.12 | Sentence | A quiet text sans |
| Condensed (Anton, League Gothic, Big Shoulders, Barlow Condensed, Oswald, Saira Condensed) | 400 to 800 | 0 to +0.01em | 1.12 to 1.18 in capitals | Capitals, four words a line at most | A normal-width sans from the same family where one exists |
| Wide (Archivo at 125%, Unbounded, Anybody, Mona Sans at 125%) | 500 to 800 | 0 to -0.035em | 1.18 to 1.2 | Either; set smaller (56 to 68px) because width does the work | A normal-width text face |
| Slab (Montagu Slab, Hepta Slab, Bitter, Alfa Slab One) | 500, or 400 for a one-weight fat face | 0 to -0.025em | 1.12 to 1.2 | Sentence | A grotesque or a slab text face |
| Mono (JetBrains Mono, Geist Mono, IBM Plex Mono, Xanh Mono) | 400 to 500 | -0.03 to -0.04em | 1.16 to 1.18 | Sentence; set smaller (52 to 68px) | A sans for paragraphs |
| Blackletter and other marks (Grenze Gotisch, Texturina) | 500 to 600 | 0 to -0.01em | 1.1 | Sentence, short heads only | A calm serif |
| Rounded (Lexend, Baloo 2, Nunito, Quicksand) | 600 to 700 | -0.03 to -0.035em | 1.14 | Sentence | A rounded or humanist text face |

Variable axes are worth using when a face has them: optical size at its maximum for display (`font-variation-settings: "opsz" 144` on Fraunces, 96 on Bricolage Grotesque), width below 100 to fit a long Vietnamese headline on fewer lines (`"wdth" 88` on Bricolage Grotesque, 82 on League Gothic), width above 100 for a wide voice (`"wdth" 125` on Archivo). Request the axis range in the font link or the setting does nothing.

## 5. Vietnamese coverage: safe faces and traps

A face without Vietnamese glyphs shows every accented vowel in the fallback font, and the word appears in two typefaces. It is the most visible fault a Vietnamese page can have, and several of the faces a model reaches for first have it.

**Do not use for Vietnamese text** (no `vietnamese` subset on Google Fonts, checked November 2026): Poppins, Lato, Bebas Neue, DM Sans, DM Serif Display, DM Mono, Instrument Serif, Instrument Sans, Syne, Outfit, Sora, Figtree, Urbanist, Rubik, Karla, Jost, Albert Sans, Schibsted Grotesk, Rethink Sans, Host Grotesk, Funnel Display, Gabarito, Golos Text, Sofia Sans, Red Hat Display, Red Hat Text, Red Hat Mono, Radio Canada Big, Bodoni Moda, Abril Fatface, Gloock, Rozha One, Young Serif, Besley, Castoro, Cardo, Libre Caslon Display, Hedvig Letters Serif, Zilla Slab, Arvo, Ultra, Six Caps, Bowlby One SC, Antonio, Teko, Silkscreen, Fira Code, Martian Mono, Fragment Mono, Sometype Mono. Fontshare faces (Satoshi, Clash, Cabinet Grotesk, General Sans, Switzer, Boska) were not part of this check; render the test line below in one before using it.

**Safe**, by class:

- Serif display: Noto Serif Display, Playfair Display, Playfair, Libre Bodoni, Prata, Yeseva One, Old Standard TT, Imbue, Brygada 1918.
- Serif for text and heads: Fraunces, Newsreader, Literata, Source Serif 4, EB Garamond, Cormorant, Cormorant Garamond, Crimson Pro, Spectral, Lora, Vollkorn, Alegreya, Piazzolla, Gelasio, Petrona, Merriweather, Roboto Serif, Noto Serif.
- Grotesque and geometric: Be Vietnam Pro, Hanken Grotesk, Inter, Inter Tight, Geist, Manrope, Onest, Epilogue, Familjen Grotesk, Bricolage Grotesque, Mona Sans, Space Grotesk, Plus Jakarta Sans, Public Sans, IBM Plex Sans, Commissioner, Geologica, Reddit Sans, Radio Canada, Wix Madefor Display, Wix Madefor Text, Afacad, League Spartan, Libre Franklin, Chivo, Archivo, Barlow, Montserrat, Work Sans, Mulish, Darker Grotesque.
- Condensed: Anton, League Gothic, Big Shoulders, Barlow Condensed, Oswald, Saira Condensed, Saira Extra Condensed, Fira Sans Extra Condensed, Archivo Narrow, Alumni Sans, Smooch Sans.
- Wide and variable: Archivo (width 62 to 125), Anybody (50 to 150), Unbounded, Roboto Flex, Science Gothic, Google Sans Flex, Encode Sans.
- Slab: Montagu Slab, Hepta Slab, Bitter, Aleo, Roboto Slab, Alfa Slab One, Bevan.
- Mono: JetBrains Mono, Geist Mono, IBM Plex Mono, Chivo Mono, Space Mono, Source Code Pro, Inconsolata, Roboto Mono, Xanh Mono.
- Rounded and friendly: Lexend, Nunito, Nunito Sans, Quicksand, Baloo 2, Varela Round, Inclusive Sans, Shantell Sans, Mali.
- Marks and scripts: Grenze Gotisch, Calistoga, Dela Gothic One, Tektur, Chakra Petch, Bungee, Patrick Hand.

**Stacked marks need room.** Vietnamese capitals carry two marks (Ấ, Ễ, Ộ, Ữ) and lower-case letters carry marks below (ạ, ệ, ụ). Use the Vietnamese leading column in section 2. A headline in capitals needs 1.12 or more; test it with "ĐẶT CHỖ, KỶ NIỆM, NHỮNG NGƯỜI THỢ" on two lines. If a headline sits inside a mask for an entrance animation, pad the mask (`padding-block: 0.14em; margin-block: -0.14em`) or the marks are cut off.

**Vietnamese often runs longer.** A headline usually takes more words than the English placeholder it replaced, so a size tuned on the placeholder wraps to four lines. Size the headline on the real Vietnamese text, and prefer a face with a width axis when it must stay large.

## 6. Loading

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Noto+Serif+Display:ital,wght@0,300;0,400;1,300&family=Hanken+Grotesk:wght@400;500;600&display=swap">
```

- Request only the weights the page uses: usually one display weight and two or three text weights.
- Axis tags go in alphabetical order with capitals first (`SOFT,WONK,opsz,wght`), and their value lists in the same order. A link with the axes out of order returns an error page and the whole family falls back, silently.
- A variable range is written `wght@400..800`; several axes as `opsz,wdth,wght@12..96,75..100,400..800`.
- The `css2` API serves Vietnamese through `unicode-range`, so no subset parameter is needed. Self-hosted files must be the full or Vietnamese build.
- Every `font-family` ends in a stack that also covers Vietnamese: `system-ui, "Segoe UI", Roboto, "Noto Sans", sans-serif` or `"Times New Roman", "Noto Serif", serif`.
- After loading, confirm the faces arrived: in the browser console `[...document.fonts].filter(f => f.status === "loaded").map(f => f.family)` must list each family. A page that silently fell back to the system font is the usual cause of "it looked better in the plan".

## 7. Checks

- The pairing was chosen from the subject, and the reason fits in one sentence.
- Display weight is 600 or lighter unless the class is a poster class.
- No more than four type sizes on any one screen, and each at least 1.3 times the next.
- Exactly one oversize element on the page, or none.
- Lead and secondary text are in the muted ink; the accent appears at most three times per screen.
- Headline tracking and leading match the row for its class, and the Vietnamese column was used for Vietnamese text.
- Every face on the page was run through `scripts/font-coverage.mjs` if the page has Vietnamese, and the loaded-fonts check listed every family.
- The headline was sized on the real text at 1440 and at 390.
