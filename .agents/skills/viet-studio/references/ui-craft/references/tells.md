# The tells of generated UI

A tell is a choice that shows up whatever the subject is. Each one is legitimate somewhere; what gives a page away is that the choice was not made, it was inherited. One tell proves little. Three in one viewport and a reader stops trusting the page.

How to use this file: read it before testing the design plan, and again with the screenshots open. For every tell found, change the decision behind it. Swapping a tell for its nearest neighbour (a teal gradient for a purple one, a pill label for an eyebrow, "rather than" for "not X but Y") keeps the default and changes its colour. If the brief asks for something on this list by name, do it well and say that it was requested.

## Contents

1. The five looks
2. Colour and surface
3. Type
4. Structure and layout
5. Chrome, labels and punctuation
6. Imagery and decoration
7. Motion and interaction
8. Copy
9. Product UI
10. Mobile apps
11. Over-correction
12. Mechanical scan

## 1. The five looks

Generated pages cluster around a handful of complete looks. If someone could guess the page's look from its category alone, or from "the category, but avoiding the obvious", the look was not chosen.

| Look | Signature | Pulled toward it by |
| --- | --- | --- |
| Warm bookish | Cream ground near `#F4F1EA`, high-contrast serif display with an italic accent, terracotta or clay accent near `#D97757`, hairline rules | Anything warm, literary, family, craft, wellness, food |
| Dark neon | Near-black ground (`#0B0B0B`, `#111`), one acid-green, cyan or vermilion accent, glowing borders, mono labels | Developer tools, AI products, security, crypto, gaming |
| Purple SaaS | White or very pale ground, indigo-to-violet gradient on hero and buttons, rounded cards, soft shadows | Any software product with no brief |
| Broadsheet | Hairline rules, zero radius, dense newspaper columns, italic serif, tracked small caps | "Editorial", agencies, anything that asks for sophistication |
| Poster brutalism | Flat saturated ground, black boxes, hard offset shadows (`4px 4px 0`), heavy condensed caps | "Bold", "fun", youth brands, events |

The way out is not the sixth look. It is to derive from the subject: its materials, its printed matter, its places, the colours of the actual product, the graphic traditions its audience already reads. A subject's world has more range than its softest rendition: books come in every cloth colour, not only cream.

## 2. Colour and surface

| Tell | Why it reads as generated | Do instead |
| --- | --- | --- |
| Purple-to-blue, purple-to-pink, or cyan-on-dark gradient, anywhere | The single most recognised default | One anchor hue, flat |
| Gradient text (`background-clip: text`) | Emphasis by effect | Weight or size; solid ink |
| Framework default swatches (indigo-500, violet-600, slate-900, the stock blue `#3B82F6`) | The palette nobody picked | Mix the colour for this page; name it |
| Hue chosen by category (blue for finance, green for health, purple for AI) | Category reflex | Take the hue from the product, the place or the brand's own objects |
| Pure `#000` text on pure `#fff`, zero-chroma greys beside a coloured accent | Unrelated neutrals | Tint neutrals slightly toward the accent hue; near-black ink |
| Tinted near-black standing in for dark mode everywhere | "Dark equals premium" | Choose dark from the scene of use |
| Aurora or mesh blobs, floating blurred orbs, radial spotlight behind the hero | Decoration with no subject | A flat ground, a photograph, or the product |
| Coloured zero-offset glow as a shadow on dark | Glow as depth | Elevation by lighter surfaces; shadows with offset and blur |
| Glass panels and backdrop blur as a style | Effect as identity | Blur only to show something is behind (a sheet over content) |
| The same soft grey shadow `rgba(0,0,0,.1)` under every box | One recipe on everything | Shadow only on things that float; tint it with the ground's hue |
| A border and a wide soft shadow on the same surface | Double containment | One or the other |
| A thick coloured stripe on the left edge of cards and callouts | Stock callout | A plain rule, a tint, or an icon and a heading |
| Accent colour spread across headings, icons, borders, backgrounds | No signal left for the action | Keep the accent for the action, the selection and focus |
| Grey text on a coloured surface | Washed out and often failing contrast | Derive secondary text from the surface hue or the foreground |

## 3. Type

| Tell | Do instead |
| --- | --- |
| Inter, Roboto, Open Sans, Poppins, Lato, Montserrat or the system sans as the display face on a page that is supposed to have a voice | A display face picked for this subject (see `typography.md`); the workhorse may stay for body |
| The second-wave defaults used without an argument: Playfair Display, Fraunces, Instrument Serif, Cormorant, DM Serif, Space Grotesk, Syne, Bebas Neue, Geist, Plus Jakarta Sans, Outfit | Set the real headline in two or three candidates and choose by what it looks like |
| One word in the headline set in italic, a colour, bold or on a highlighter band | One weight, one style, one colour per heading. Stress with a line break or a second line at a second size |
| Tracked uppercase labels: eyebrows, table heads, nav links, tags, buttons | The body face one step smaller, sentence case, no letter-spacing |
| Monospace for labels, captions and meta to signal "technical" | Mono for code, figures in columns, measurements, or when the product is a terminal |
| Italic serif display as a flourish | Roman display; italic for titles of works and real emphasis |
| Section headings barely larger than body (under about 40px on a 1440 marketing page) | A clear step: display about 1.5 times the section head, section head about twice the item title |
| Every heading centred | Left-align by default; centre only over a symmetric composition |
| More than three weights, more than two families | Two weights far apart (400 and 700, or 300 and 800); two families at most plus one for code |
| Display line-height left at 1.2 or more; body at 1.2 | Display 1.0 to 1.15; body 1.5 to 1.7 |
| Straight quotes, three dots, hyphens for ranges, double hyphens | Curly quotes, a real ellipsis, proper apostrophes |
| A heading ending on a single stranded word | `text-wrap: balance` on heads, `pretty` on body, or rewrite |
| Text shrunk to fit a box (10px captions, 13px paragraphs) | Shorten the text or enlarge the box |

## 4. Structure and layout

| Tell | Do instead |
| --- | --- |
| The template order: hero, logo row, three features, testimonials, pricing, call to action, four-column footer | Sections that only this business has, in the order of its argument (`page-types.md`) |
| Everything in a card; identical cards in a grid; a card inside a card | Whitespace, then a rule, then a tinted band, then a card. One level of containment |
| Three equal columns of icon in a rounded tile, heading, two lines | A list with real facts, a split with the feature shown, or tiles of unequal size |
| Bento grid of gradient tiles holding fake UI | A bento only when the tiles hold real, different things, one clearly the lead |
| Split hero by habit: headline left, picture right | Take it only when the picture is the strongest thing; otherwise let the action, the list or the type be the hero |
| Four things stacked on the centre line (label, headline, sentence, buttons) | At most two centred elements; break one alignment |
| The same gap and the same separator between every section | Vary the rhythm: tight inside a group, generous between groups; different separators at different seams |
| Zigzag of alternating image-left, image-right rows | Mirror a split once at most; change ratio and composition instead |
| A page of small things on a wide canvas: narrow text column with an empty right half, thin sections of a heading and one line | Give each section mass: a large visual, a full-width list or table, or a statement set big |
| A heading sitting closer to the section above than to its own content | At least twice the space above a heading as below it |
| Content that keeps stretching past 1440px; grids gaining columns on wide screens | Cap the container (72 to 90rem); let gutters grow |
| A hero that is 100vh tall with a third of it empty | Size to content, centre it, spend spare height on the visual or the type |
| A row leaving one orphan on its last line (5 + 1 logos, 3 + 1 cards) | Change the count or the columns so rows fill |
| Numbered markers 01, 02, 03 on parallel features | Numbers only for a real sequence, as an ordered list |
| A page ending on an email sign-up it has no reason to have | End on the page's own action, or on the last strong section |
| The stock navigation (logo left, five links, button right, hairline under) and stock footer (four link columns, social icons, copyright) without thought | Size the navigation to the real destinations; a footer that closes the page: a line, an address, the real links |

## 5. Chrome, labels and punctuation

| Tell | Do instead |
| --- | --- |
| An eyebrow: small label above a heading that only names what follows ("Features", "How it works", "Trusted by") | Delete it. If the heading then lacks a subject, the label becomes the heading |
| Meta strings joined with middle dots: `Design · 5 min read · 2026` | Separate lines, columns, or commas in a sentence |
| An arrow glued to every link and button: `Learn more →` | A verb that says what happens; an icon only where direction is information |
| A coloured dot before labels and nav items | A dot only for live state, with text beside it |
| `WORD — fragment` labels with a spaced dash | A sentence, or two elements |
| Pills and badges everywhere: "New", "Beta", "v2.0", "Most popular" | A badge only when it states a fact the reader needs now |
| Rotated vertical text, "scroll" cues, city and weather strips, coordinates, fake version numbers | Remove; keep any real fact as a caption or footer line |
| A hand-drawn browser bar with three traffic lights around a mock | A real screenshot in a plain frame with the page's radius |
| Decorative code or terminal blocks on a product that is not a developer tool | Show what the product actually looks like |
| Small grey credit captions under stock pictures | One credits line in the footer |

Small type before a heading is fine when it carries a fact the reader lacks: a date, a byline, a filename, a unit, a real category on an index card, a live status.

## 6. Imagery and decoration

| Tell | Do instead |
| --- | --- |
| Emoji as feature icons or bullets | One icon set, one stroke weight, or no icon |
| An icon in a pastel rounded square above every heading | Inline icon at text size, or remove |
| Invented dashboard as the hero: styled boxes, fake charts, round fake numbers | A capture of the real product; if it does not exist yet, a faithful build with obvious sample data |
| A drawn SVG illustration of the subject (a loaf, a plant, a mascot, a skyline) | A photograph, the product, or type at scale |
| Stock illustration packs, 3D blobs, isometric scenes, abstract "connected nodes" | Nothing, or a diagram of the real system with labels |
| Empty gradient rectangles where pictures should be | A real image, or set the fact in type |
| A row of 20 identical marks to represent a quantity | The number, set large |
| Stock faces beside invented quotes; grey silhouettes for a team | People only when real and supplied |
| A logo wall of companies that were never named | Only logos the user supplied and may use |
| Photos as mood only: a laptop on a desk, a city at night, hands on a keyboard | A picture passes if removing it loses a fact |
| Sparklines, progress rings and gauges as decoration on a marketing page | Real data, or none |
| A decorative dot grid or stripe background with nothing measured on it | A plain ground |

## 7. Motion and interaction

Motion has its own skill (`motion-craft`); these are only the giveaways.

| Tell | Do instead |
| --- | --- |
| Every section fades and rises as it scrolls into view | One choreographed entrance and one scroll sequence written for this page (see `ambition.md`); on a quiet surface, nothing |
| Every card lifts and gains a shadow on hover | One hover signal, only on things that are clickable |
| Images that zoom or rotate on hover | Feedback on the container |
| Bounce or overshoot on ordinary UI | A plain ease-out |
| Counting-up numbers, typing headlines, cursor followers, parallax or tilt applied to everything | Remove; movement that shows this subject doing something (a route drawing, a product parting into layers) is a different thing |
| Auto-rotating carousel of testimonials | A static set, or one strong quote |
| A marquee of logos or words by default | A static row |
| A toast celebrating something the user can already see | Silent success; toasts for failures and invisible effects |

## 8. Copy

Words give a page away as fast as visuals. The longer treatment is in `copy.md`.

| Tell | Do instead |
| --- | --- |
| Headlines that fit any company: "Build faster", "Your all-in-one platform", "The platform that grows with you" | A noun only this product has: "Payroll that files its own tax forms" |
| Inflated vocabulary: seamless, effortless, powerful, robust, elevate, unlock, unleash, empower, supercharge, next-generation, world-class, cutting-edge, game-changing, reimagine, journey | The fact the word was standing in for |
| Stock frames: "In today's fast-paced world", "Say goodbye to", "Whether you're X or Y", "It's not just X, it's Y", "Not a tool. A platform." | State the positive fact once |
| Two clipped fragments as a headline: "Nine islands. One timetable." | A plain sentence, or a name with a claim under it |
| A strip of three or four round statistics: "10k+ users", "99.9% uptime", "3x faster" | Only supplied figures, each with its unit and context |
| Three polished testimonials, each with a number and a punchline | Real quotes, word for word, or none |
| Placeholder cast: Jane Doe, Sarah Chen, Acme, Nexus, Lumen, Northwind | The brief's real names; samples that are obviously samples |
| Vague buttons: "Get started", "Learn more", "Submit" | The verb and the object: "Book a table", "Download the report" |
| "Oops! Something went wrong" | What failed, why if known, what to do next |
| Triads of adjectives: "fast, simple, powerful" | One specific claim |
| The page talking about itself: "This section shows", "Below you'll find" | Just show it |
| A copyright year older than this year | The current year |

## 9. Product UI

Dashboards and tools fail differently. The tell is strangeness or decoration where a fluent user expects the standard thing, and thinness where they expect density.

| Tell | Do instead |
| --- | --- |
| "Good morning, Alex" above four stat cards, each with an icon tile and a green "+12.5%" | Lead with the object the tool is about (the queue, the ledger, the timeline); show a trend only if it is measured |
| The KPI wall: six gauges, donuts and sparklines that answer no question | One figure that matters, one chart that explains it, one table to act on |
| Cards where a table belongs | Tables for comparable rows; cards only for unlike things |
| Only the happy state drawn | Loading, empty, error and full for every region that loads data |
| A centred spinner over the whole content area | A skeleton in the shape of what is coming |
| "No data" as an empty state | What belongs here, and the one action that fills it |
| Marketing scale inside an app: 48px page titles, 96px section gaps, 56px buttons | A fixed, tighter scale: 13 to 14px UI text allowed, controls 32 to 40px, 1.125 to 1.2 ratio |
| A display face on buttons, labels and data | One workhorse family for the interface |
| Invented controls for standard jobs: custom scrollbars, novel toggles, a non-standard modal | The platform's control, themed |
| A modal for everything | Inline editing, a side panel, or a page; modals for interruptions |
| A sidebar by reflex with four items in it | A top bar until there are more than about seven destinations |
| Accent colour on inactive things; colour-only status | Accent for action, selection and state; status with a word or icon |
| Donut and pie charts; dual-axis charts; a rainbow of series colours | Bars or a table; small multiples; one emphasised series |
| Entrance animation on every page load | No load choreography; motion only for state change |

## 10. Mobile apps

| Tell | Do instead |
| --- | --- |
| A web page in a phone frame: hamburger menu, footer, hover states | Tab bar or stack navigation, the platform's sheets and controls |
| Everything a card with a shadow | Grouped lists with separators |
| Touch targets under 44pt, text at fixed sizes that ignore the system setting | 44pt minimum, text that scales |
| A gradient header on every screen | The platform's navigation bar |
| A custom modal sliding from the wrong edge | The platform's sheet |
| One accent tint washed over every screen | Accent on actions and selection only |

## 11. Over-correction

Rules produce their own tells. Watch for these after a pass of fixes.

| Rule applied | What it breeds | Counter |
| --- | --- | --- |
| No purple gradient | A teal or orange gradient in the same place | Remove the gradient, not the hue |
| No eyebrow | A pill, a numbered marker or an icon doing the same job | Open the section with the heading itself |
| No cream and terracotta | Sage and mustard: the same softness one step along | Change contrast and structure, not only hue |
| No cards | Bordered boxes that are cards in all but name | Group by space and alignment |
| No Inter | The next most common face, unexamined | Choose by setting the real headline |
| No invented numbers | Vague superlatives filling the gap | A plainer, true sentence |
| No em dashes or "not X but Y" | Comma splices; "rather than", "instead of" | Colons and full stops; state the positive |
| Be bold | Boldness everywhere | One signature moment that everything else serves, with calm sections beside it |
| Avoid every tell | A pale, flat, motionless landing page nobody remembers | Set the ambition and fill in the wow budget (`ambition.md`) |
| Avoid templates | Novel navigation nobody can use | Keep conventions where people operate; spend novelty on the idea |

## 12. Mechanical scan

Some tells can be found by searching the code. A clean scan proves nothing about hierarchy or taste; it only clears the countable ones. Run from the project root and adjust the file globs.

```bash
G='--include=*.css --include=*.scss --include=*.html --include=*.tsx --include=*.jsx --include=*.vue --include=*.svelte --include=*.astro'

# gradients and gradient text
grep -rnE $G 'linear-gradient|radial-gradient|conic-gradient|bg-gradient-to|background-clip:\s*text|bg-clip-text' src

# stock palette classes and the usual hexes
grep -rnE $G '(bg|text|from|to|via|border|ring)-(indigo|violet|purple|fuchsia)-[0-9]{2,3}|#(6366f1|8b5cf6|7c3aed|a855f7|3b82f6)' src

# tracked uppercase labels
grep -rnE $G 'text-transform:\s*uppercase|\buppercase\b.*tracking-|tracking-(wide|wider|widest)|letter-spacing:\s*0?\.[1-9]' src

# template punctuation and emoji
grep -rnE $G ' · .* · |&middot;|→</|&rarr;' src
grep -rnP $G '[\x{1F300}-\x{1FAFF}\x{2600}-\x{27BF}]' src

# the floor: transition all, vh heroes, 100vw, removed outlines
grep -rnE $G 'transition:\s*all|transition-all|height:\s*100vh|min-h-screen|h-screen|100vw|outline:\s*(none|0)|outline-none' src

# stock copy
grep -rniE $G 'seamless|effortless|supercharge|unleash|unlock the|elevate your|empower|next-generation|world-class|game-chang|get started|learn more|lorem ipsum|jane doe|acme' src
```

Read every hit; several have legitimate uses (a gradient scrim under text on a photograph, `outline: none` beside a replacement ring, uppercase on a wordmark).
