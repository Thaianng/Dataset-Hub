# Page templates

A good start from a template is a page nobody can trace back to it: the structure was chosen for what the visitor came to do, the sections hold the user's real material, and the colours and type belong to the subject. The usual failure is the opposite order. The template gets a new headline and a new accent colour, keeps every section in the shipped order, and the sample prices, names and figures go out the door as if they were facts.

The templates here are scaffolding with working parts (responsive layout, both themes, focus, form states, keyboard navigation). The value is in keeping those parts and replacing everything a visitor can see.

## What ships

All files are in `assets/`. Each is one self-contained HTML file: inline CSS, a few lines of inline JS, no build step, no dependency except an optional Google Fonts link that can be deleted.

| File | What it is | Shape | Reach for it when |
| --- | --- | --- | --- |
| `assets/landing.html` | Product or service page | The action is the hero (a working estimator beside the headline), then process rows, one wide picture, a spec table, a specimen band, questions, close | Someone must understand an offer and act on it |
| `assets/dashboard.html` | Data-dense app screen | Side rail, page header with the primary action, filters, a stat strip, chart beside two small panels, sortable table | Someone works in the screen daily |
| `assets/article.html` | Long-form or documentation page | Contents rail that tracks the section in view, a 66-character reading column, code, table, note, quotation, figure, footnotes, previous and next | Someone came to read or look something up |
| `assets/deck.html` | Slide deck | Ten slides in ten layouts, keyboard and swipe navigation, progress, speaker notes, one-page-per-slide print | Someone will present it or send it as a PDF |
| `assets/form.html` | Booking, sign-up or data entry | Choice rows, fields, live summary, error summary, loading and success states, a field-state reference sheet | The page exists to collect an answer |
| `assets/showcase.html` | Expressive, scroll-driven page for a launch, a brand, an event or anything asked to impress | The first five screens are one pinned scene that scroll drives from dusk through night to dawn, with a clock that scrubs; then a statement whose words fill in, counted figures, stacking offer cards, a marquee, tilting plates and a dark closing band with the form. Complete as a still page with reduced motion or no script | The page has to be remembered, or the user asks for effects, motion, "ấn tượng", "wow" |
| `assets/portfolio.html` | Work index | One sentence, then the list of projects as the hero, one opened case, about, contact | The work, archive or list is the reason to visit |
| `assets/base.css` | The shared token block and reset | Standalone copy of what every template inlines | Starting a page that none of the templates fits |

`scripts/check-page.mjs` checks a finished page (see step 6). `references/structures.md` describes about thirty more page structures that can be built from the same parts. `references/adapting.md` is the method for turning a template into a specific page.

## Workflow

### 1. Name the job, then the surface

Write one line before opening any file: who arrives, and what they came to do. The verb decides the page more than the industry does.

| The visitor came to | Surface | Start from |
| --- | --- | --- |
| Decide and act: sign up, buy, book, hire, attend | Persuade | `landing.html` when the offer needs explaining and comparing; `showcase.html` when the page must make someone feel something first; `form.html` when the action is the whole page |
| Do recurring work on data | Operate | `dashboard.html` |
| Understand or look up | Read | `article.html` |
| Follow a presenter, or read slides alone | Present | `deck.html` |
| Hand over information | Collect | `form.html` |
| Browse a body of work or a list | Index | `portfolio.html` |

On an operate surface the layout, navigation and controls stay the standard ones for the category, and character comes only from type, palette, density and one distinctive move (for example, service health drawn as a route map). On a read surface the frame carries the character (top bar, rail, section openers, how code and tables are set) and the reading column stays calm. Only persuade and index surfaces let the subject restructure the whole page.

If none fits, read `references/structures.md` and build from `assets/base.css`.

### 2. Take stock of the material

List what the user has actually supplied: copy, product screens, photographs, figures, prices, quotes with names, logos they may show. Then apply one rule: a section whose content would be facts nobody gave does not exist. No invented customer counts, no plausible-sounding testimonials, no row of made-up client marks, no "trusted by". What can always be shown honestly: what the thing is and its real limits, one worked example, the real price, real answers to real objections, a changelog with real dates.

When a section needs content the user has not given yet, keep it as a marked sample (step 5) and tell them in the handoff which parts are sample.

### 3. Copy the file, do not edit it in place

Copy the template out of `assets/` into the project under the page's real name (`index.html`, `pricing.html`). The skill's copy stays clean for next time.

### 4. Adapt in this order

Read `references/adapting.md` before this step when the page is for a real brief rather than a quick demo. The order matters, because each step constrains the next:

1. **Content.** Write the real headline, the one sentence under it, and the content of each section. Cut every section that has nothing to say.
2. **Structure.** Rebuild the first screen around the subject: what is the single strongest real thing (the product at work, the price, the date and place, the list, a photograph)? That is the hero, not necessarily text beside a picture. Then make at least two structural changes from the shipped order: drop one section, and either promote another into the hero's place or reorder a neighbouring pair for a reason you can state ("the price is the pitch, so it goes before the example").
3. **Tokens.** Replace the two colour blocks. Run the checker for contrast.
4. **Type.** Replace the font stacks with a pairing from `ui-craft/references/type-library.md` (eighteen tested pairings with links, weights and tracking), keeping Vietnamese coverage (below). Keep the display weight at 600 or under and the `h1` at 72 to 96px on a desktop; `showcase.html` shows the register (a light Didone at about 92px, an 82rem container, one sky scene as the only loud thing).
5. **Details.** Radius, density, the divider language, the button voice. One choice of each for the whole page.

Changing only step 3 is a recolour, and a recolour is still the template.

### 5. Replace the sample content

Every invented fact in a template sits inside an element marked `data-sample`, each page starts with a `.sample-note` bar, and missing pictures are `.slot` boxes that say what belongs in them. Work through them:

- Replace the content, then remove the `data-sample` attribute from that element.
- Replace each `.slot` with a real `<img>` (with `alt`, `width` and `height`) or delete the figure. An empty frame never ships.
- Delete the `.sample-note` bar last, when no sample content remains.
- In `form.html`, delete the "Field states" reference sheet and replace `fakeSend()` with the real request.

If the user wants a demo with sample content, keep the markers and say so. Do not strip the markers and leave the invented numbers.

### 6. Verify with evidence

Run the structural check on the finished page:

```
node scripts/check-page.mjs path/to/page.html           # while working
node scripts/check-page.mjs path/to/page.html --ship    # leftover sample content is an error
```

It checks the document shell, one `h1`, heading order, labels on controls, alt text, no network dependencies beyond fonts, the presence of dark theme, focus and reduced-motion rules, the contrast of every token pair in both themes, and what sample content remains. It reads text only, so it cannot see layout.

Then look at the page. Take screenshots at 1280 and 390 pixels wide, in light and dark, with whatever headless browser the project already has, and read them. Check 360 pixels for horizontal scroll (`document.documentElement.scrollWidth` must equal the viewport width). Walk the page with Tab: the focus ring must be visible on every stop, in order. For the deck, step through every slide and print to PDF once.

Last, the thumbnail test: put a screenshot of the result beside the template it came from, shrunk to about 300 pixels wide. If they read as the same page in different colours, go back to step 4.2.

## The shared system

Every template begins with the same block, copied from `assets/base.css`, between `/* base:start */` and `/* base:end */`. Nothing below that block uses a literal colour or font name, so the block is the whole theme.

| Group | Tokens |
| --- | --- |
| Neutrals | `--bg` page, `--surface` panels and inputs, `--sunken` bands and code, `--ink`, `--ink-2`, `--ink-3` text in three strengths, `--line`, `--line-strong` |
| Accent and state | `--accent`, `--accent-ink` (text on accent), `--accent-soft` (tints), `--focus`, and `--ok`, `--warn`, `--err` each with a `-soft` background |
| Type | `--font-sans`, `--font-serif`, `--font-mono`; `--font-display` and `--font-body` point at one of them; `--weight-head`, `--tracking-head`; sizes `--text-xs` to `--text-3xl`; `--leading-tight`, `--leading-body` |
| Space and shape | `--space-1` to `--space-9` on a 4px base, `--radius-s`, `--radius-m`, `--container`, `--gutter`, `--measure`, `--control` (44px minimum target) |
| Motion | `--dur`, `--ease` |

Shared classes: `.container`, `.btn` and `.btn--quiet`, `.slot`, `.sample-note`, `.skip-link`, `.visually-hidden`, `.num` (tabular figures). Breakpoints are `60rem` (two columns become one) and `40rem` (phone); the dashboard, article and portfolio switch at `56rem`.

Dark theme is the second `:root` block inside `prefers-color-scheme: dark`. To add a manual switch, repeat that block under `:root[data-theme="dark"]` and guard the media query with `:root:not([data-theme="light"])`.

For building a token system from a brand, or for ready-made themes to paste into the block, use `design-tokens`.

## What every page keeps

These are the working parts. Adapt around them; do not lose them.

- **One file that opens from disk.** No CDN scripts, no framework. If the project is React or another framework, port the markup into components and the token block into the global stylesheet (`references/adapting.md` has the mapping).
- **Responsive to 360px** with no horizontal scroll. Wide tables and code scroll inside their own focusable region instead.
- **Light and dark** from the same tokens. Any colour added later goes in as a token in both blocks.
- **Visible focus** from `:focus-visible` in the base. On an inverted band, set `--focus` to the band's text colour, as `.close` in the landing page does, or the ring disappears.
- **Reduced motion** handled once in the base. Six of the templates are quiet on purpose and ship only state feedback: 160 to 200ms transitions, a loading pulse and a spinner. `showcase.html` is the expressive one: entrance, pinned scroll scene, reveals and pointer response, all behind a `.motion` class that is absent with reduced motion or no script. Do not hand over a quiet template for a page that is meant to impress; start from `showcase.html`, redraw its scene for the subject, and use `motion-craft` (its `showpiece.md` reference) for the rules.
- **Semantic structure.** One `h1`, landmarks, real `<table>`, `<ol>` with CSS counters for numbered steps (never a typed "01" label), `<details>` for questions, `<dl>` for facts, `<button>` for actions and `<a>` for navigation.
- **States are attributes.** `aria-invalid`, `disabled`, `readonly`, `aria-busy`, `aria-pressed`, `aria-current`, `aria-sort`, `hidden`, `data-state`. The CSS styles the attribute, so any script or framework that sets it gets the look.

## Sizes worth keeping

At a 1280 to 1440 pixel desktop, measured in the templates:

- Hero headline 60 to 84px, about one and a half times the section headline. Section headlines 40 to 52px: a section headline under 40px on a marketing page is the most common reason it looks unfinished. Item titles about 24px, lead 19 to 21px, body 16px, captions 14px.
- Headline of seven words or fewer, one sentence of lead, one or two actions. A second action is quieter than the first.
- Reading column 60 to 75 characters. App screens drop body text to 14px and tighten leading to about 1.45.
- Navigation bar 56 to 80px tall. Inputs and buttons 44 to 56px tall. Table rows 44 to 56px in an app, 56 to 72px on a marketing page.
- Section spacing 72 to 128px on a marketing page, and the gap must be earned by what it frames: a large gap under a thin section reads as a hole, so enlarge the content before the gap.
- A landing page is six to nine sections including hero and footer. Fewer than five is a strip.
- Never the same composition in two neighbouring sections, and a text-beside-picture row is mirrored at most once per page.

## Tells to keep out

The templates avoid these on purpose. Do not add them back while adapting.

| Tell | Do instead |
| --- | --- |
| Purple-to-blue gradients, gradient text, glows | Flat colour from the tokens; one accent used for links, selection, data and state |
| Three identical rounded cards in a row, each an icon over a heading | Rows parted by hairlines, a table, or one large item with two small ones |
| Small tracked uppercase label above every heading | A heading that says it; a label only where it names a field or a column |
| Emoji as icons | Text, or a small inline SVG with `aria-hidden` |
| One italic or coloured word in the headline | A plain sentence that makes a claim |
| Meta joined with middle dots ("5 min · Design · 2026") | A `<dl>` or separate spans with spacing |
| Cream with terracotta, or near-black with acid green | A palette taken from the subject |
| Stat row of invented numbers, logo cloud, stock testimonials | Only figures, marks and quotes the user supplied |
| Everything centred | Left-aligned heads; centre only over a symmetric body |
| "01 / 02 / 03" typed over headings | `<ol>` with a counter, where the steps are a real sequence |

Judging whether a finished page looks designed is `ui-craft`'s job; auditing an existing one is `ui-audit`'s.

## Vietnamese text

The default stacks lead with Be Vietnam Pro and Source Serif 4, which cover the full Vietnamese alphabet, and fall back to system faces that also do. When replacing type:

- Check the face has a Vietnamese subset before choosing it. Many popular display faces cover only basic and extended Latin, and the browser silently draws the marked vowels from another font.
- Keep `--leading-tight` at 1.15 or more. At 1.0, a capital with two marks touches the line above.
- Keep heading tracking no tighter than about -0.02em, and avoid all-capitals for Vietnamese headings.
- Never put `overflow: hidden` on a box whose first line is a tight heading.
- Set `lang="vi"` on the page, or on the element when Vietnamese sits inside another language.
- Paste this test line at every weight and size in use and look for a letter that is heavier or sits lower than its neighbours: `Những trang sách cũ: ấ ầ ẩ ẫ ậ ế ề ễ ệ ố ỗ ộ ớ ờ ợ ứ ữ ự ỷ ỹ Ẩ Ễ Ỗ Ữ`

Every template contains some Vietnamese sample text for this check; `landing.html` and `article.html` have the most.

## Notes per template

- **Landing.** The estimator is the example of a working control as hero. If the page has no calculation to offer, the hero object becomes whatever the visitor acts on: the booking times, the download buttons, the email field with a sample issue, the product with its price. The specimen band is a slot for the one thing only this subject can show.
- **Dashboard.** The stat strip is one row parted by hairlines, deliberately not three cards. A headline number that changes over time shows its recent history beside it. Status is never colour alone: each status has a shape and a text label. The "Needs attention" panel is the pattern for an empty state (say what is true and what would put something here) and "Carrier scorecard" for a loading state (keep the heading and size, pulse only the content).
- **Article.** For documentation, the top bar becomes the product's docs navigation and the rail stays. For an essay, delete the rail and centre the column. The print stylesheet drops navigation and keeps code, tables and notes from splitting across pages.
- **Deck.** One `<section class="slide slide--…">` per slide; everything inside is sized in `em`, so the deck scales from one `font-size`. Keys: Right, Space and PageDown go forward; Left, Shift+Space and PageUp go back; Home and End jump; N shows notes; F is full screen. The slide number lives in the URL hash. A slide title states the point of the slide ("Load time has doubled in six releases"), not its topic ("Performance"). Without JavaScript the slides stack as a scrolling page.
- **Form.** Errors appear on submit or when a field is left, never while typing; a field already in error clears as soon as it is fixed. The error summary takes focus and links to each field. Error text says what to do ("Add the part after the dot"), not what is wrong with the user. Success replaces the form and repeats what was submitted.
- **Showcase.** The scene is the template; the sample subject (an overnight ridge walk) is not. Decide what scroll means for the new subject (time passing, a descent, an assembly, a before and after), redraw the layers for it, and keep the mechanics: one `--p` variable written per frame, ramps derived from it in CSS, stops whose `--c` places them along the scroll, and the clock keyframes in the script matched to those stops. Keep copy over the part of the scene that stays dark. The file header explains the `.motion` switch; never move a hidden start state outside it. Capture it at several scroll positions and once with reduced motion before calling it done, because one screenshot of this page shows only its first frame.
- **Portfolio.** The list is the hero. Rows are links with the facts in columns, the first row set larger. It also serves a personal site, a publication archive, or a list of talks or releases.

## Done when

- The job and the chosen structure can be stated in one sentence, and the first screen shows the subject's strongest real thing.
- At least two structural changes separate the page from the shipped template, and it passes the thumbnail test.
- `check-page.mjs --ship` exits clean: no errors, no leftover sample content, every token pair at or above its contrast floor in both themes.
- Screenshots at 1280 and 390 wide, light and dark, have been looked at; there is no horizontal scroll at 360.
- Every interactive element is reachable by keyboard with a visible focus ring, and each state the page can reach (empty, loading, error, disabled, success) has been seen.
- No invented metric, testimonial, logo or person is presented as real, and the handoff names anything still sample.
