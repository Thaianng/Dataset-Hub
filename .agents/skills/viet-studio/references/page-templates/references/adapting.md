# Adapting a template

How to turn a shipped template into a page for one specific subject. Read it at step 4 of the workflow, whenever the page is for a real brief.

The order is content, structure, tokens, type, details. Each later step is cheap to redo and each earlier one is not: a new palette on the wrong structure is wasted, and a structure built before the copy exists gets sized for sentences that never arrive.

## Contents

1. Write the content first
2. Rebuild the first screen around the subject
3. Cut, promote, reorder
4. Replace the tokens
5. Replace the type
6. Shape, density and the small voices
7. Pictures
8. Three worked adaptations
9. Porting into a framework
10. Is it adapted? Six checks

## 1. Write the content first

Open a scratch file and write, in plain text, before touching the HTML:

- The headline: seven words or fewer, a claim or a plain description that only this subject could make. "Print two hundred copies, not two thousand" belongs to one business; "Printing, reimagined" belongs to none.
- The one sentence under it: who it is for and what they get.
- The action, in the visitor's own verb, and the one line of terms that removes the first hesitation ("No card needed now").
- For each section you intend to keep: its heading (six words or fewer) and its actual content, as rows, figures or sentences.

Then delete every section for which you could not write real content. If what remains is fewer than five sections for a landing page, the page is a strip: either gather more material from the user or choose a smaller shape (a column hero and one section is a legitimate page for a waitlist).

Copy rules that separate a written page from a generated one:

- Headings state something. "What we print" over a table is fine. "Powerful features" over anything is not.
- Numbers come with their unit and their source. "5 working days" is a fact the user can confirm; "10x faster" is not.
- Buttons say what happens next: "Send your file", "Book and pay at the studio", "Start free". Not "Get started", "Learn more", "Submit".
- Empty states and errors are written by the same hand as the headline.
- No sentence that could be moved to a competitor's page unchanged.

For the prose itself, use `plain-writing`.

## 2. Rebuild the first screen around the subject

The first screen is where a template is most recognisable, so it is where the most change goes. Ask: what is the single strongest real thing this subject has?

| The strongest real thing is | The first screen becomes |
| --- | --- |
| Something the visitor can do right now (get a quote, pick a time, search, subscribe) | The control itself, large, beside or under a short head. This is what `landing.html` ships |
| The product's own screen | A real capture on seven of twelve columns, running off the edge, or a banner head with the capture full width beneath |
| A photograph (a room, a dish, an object) | The photograph full-bleed, the head on its calmest area |
| A date and a place | The date and place set as the headline, tickets beside them |
| A list (lineup, menu, issues, projects) | The list, with a small head above. This is what `portfolio.html` ships |
| A price | The price in the headline or directly under it |
| A number the user supplied | The number at display size with the sentence that says what it means |
| A sentence | The sentence, across eight to twelve columns, and nothing else |
| Nothing but facts | A banner half the screen tall, and the first section visible above the fold |

Mechanically, in `landing.html`: the hero is a two-track grid (`.hero .container`). Change the track ratio (`6fr 5fr` to `5fr 7fr`), swap which child holds what, or collapse to one track and let the head span the container. Replace `.estimate` with the subject's object. Keep `.hero__facts` only if there are three true facts worth the space; otherwise delete it.

Do not keep the estimator with different labels unless the subject really has a calculation. A fake control is worse than no control.

## 3. Cut, promote, reorder

Make at least two structural changes and be able to say why.

- **Cut one section.** The usual cut is the one whose content you struggled to write.
- **Promote or reorder.** Move the section that carries the argument to second place. If buyers ask about price first, pricing goes before the example. If the product is unfamiliar, the worked example goes first and the spec table drops down or out.

Then check rhythm:

- No two neighbouring sections share a composition. If a table follows a table, turn one into rows beside a heading or into a statement.
- A dense section (table, grid, index) is followed by a quiet one (statement, one wide picture).
- One or two bands (a change of ground) per page. More reads as stripes.
- The page ends on the job: the action again, or the practical facts. Not on an email field unless the subject is a publication.

What each template can lose without breaking:

| Template | Safe to cut | Keep |
| --- | --- | --- |
| Landing | Hero facts, showcase, specimen band, either the steps or the spec table | Nav action, one proof section, questions or a close |
| Dashboard | Stat strip, chart, either side panel, pagination | Page header with the primary action, filters over the thing they filter, table states |
| Article | Contents rail (short pieces), byline, figure, footnotes, pager | Title, standfirst, measure, code and table styling |
| Deck | Any slide; any layout you do not use | Controls, progress, hash sync, print rules |
| Form | Choice rows, summary panel, the reference sheet (always cut before shipping) | Labels, hint and error wiring, error summary, busy and success states |
| Portfolio | Filter, opened case, about | The index, the contact |

## 4. Replace the tokens

The theme is the block between `/* base:start */` and `/* base:end */`. Two ways to change it:

- Edit the values in place, in both the light and the dark block.
- Or paste a second block after `/* base:end */` that redefines only what changes. Later declarations win, the diff stays small, and the original remains for reference.

Choose colours from the subject, not from habit. Ask what the subject's own materials look like: its packaging, its building, its paper, its screen. Then:

1. **Ground and ink first.** `--bg` and `--ink` set the temperature of the whole page. A neutral with a slight tint toward the accent's hue looks intended; pure `#ffffff` on `#000000` looks unconsidered.
2. **`--surface` and `--sunken`** sit one step either side of `--bg`. In light themes surface is lighter than the ground and sunken darker; in dark themes surface is lighter and sunken darker still.
3. **Three inks.** `--ink-2` for secondary text, `--ink-3` for captions. `--ink-3` must still reach 4.5:1 on both `--bg` and `--surface`.
4. **Lines.** `--line` is a hairline you can barely see. `--line-strong` draws input borders and must reach 3:1 on `--surface`.
5. **One accent.** It is used for links, the current item, selection, focus and the first data series. `--accent-ink` is the text colour on an accent fill; with a light accent (a yellow, a pale green) it is dark. `--accent-soft` is the accent at roughly 12 to 15% over the ground.
6. **State colours** stay recognisably green, amber and red unless the accent is one of those hues. If the accent is red, errors must never rely on colour alone: keep the message text and add an icon or a border change.
7. **Dark theme** is designed, not inverted: the ground is a very dark tint of the same hue (not pure black), the accent gets lighter and less saturated, and soft backgrounds get darker rather than paler.

Run `node scripts/check-page.mjs page.html` after every palette change. It computes the contrast of twenty token pairs in both themes and fails on any below its floor.

A complete retheme, checked with the script and by screenshot (a public garden: green accent, serif headings, square corners):

```css
/* base:end */
:root {
  --bg: #f2f4ef; --surface: #fbfcfa; --sunken: #e3e8df;
  --ink: #18201b; --ink-2: #414c44; --ink-3: #5c685f;
  --line: #d3dacf; --line-strong: #7c8a7f;
  --accent: #23583a; --accent-ink: #ffffff; --accent-soft: #d7e6da; --focus: #23583a;
  --font-display: var(--font-serif);
  --weight-head: 400; --tracking-head: -0.01em;
  --radius-s: 0px; --radius-m: 0px;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #111612; --surface: #171d18; --sunken: #0a0e0b;
    --ink: #e6ece6; --ink-2: #aebaaf; --ink-3: #8a988c;
    --line: #29322b; --line-strong: #647267;
    --accent: #7cc796; --accent-ink: #08210f; --accent-soft: #17301e; --focus: #7cc796;
  }
}
```

One short block changes the ground, the accent, the headline face and weight, and the corner shape. That is a retheme. It is still not an adaptation until steps 1 to 3 are done.

For deriving a full palette from a brand colour, type scales, or a set of ready themes, use `design-tokens`.

## 5. Replace the type

Three stacks do all the work: `--font-sans`, `--font-serif`, `--font-mono`. `--font-display` and `--font-body` each point at one of them. To change the character of a page, change where those two point before changing any face:

| Display | Body | Reads as |
| --- | --- | --- |
| sans | sans | Product, tool, neutral (the default) |
| serif | sans | Institution, publication, considered purchase |
| serif | serif | Document, essay, book |
| mono | sans | Developer tool, technical reference. Never mono for running text |

Then, if the default faces are wrong for the subject, replace them:

- One family for display and one for body is the limit. A third is for code only.
- Every face must cover Vietnamese if the page will ever carry it. Families with a Vietnamese subset on Google Fonts at the time of writing include, for sans: Be Vietnam Pro, Inter, Roboto, Noto Sans, Open Sans, Source Sans 3, Montserrat, Manrope, Lexend, Work Sans, IBM Plex Sans, Space Grotesk, Plus Jakarta Sans, Bricolage Grotesque, Archivo; for serif: Source Serif 4, Noto Serif, Lora, Merriweather, Playfair Display, EB Garamond, Fraunces, Literata, Newsreader, Crimson Pro, Spectral; for mono: JetBrains Mono, Roboto Mono, IBM Plex Mono, Source Code Pro. Some widely used families, Poppins and DM Sans among them, have shipped without it. Coverage changes, so confirm with the test line in guide.md at every weight you load.
- Keep a covered face as the first system fallback too (`system-ui`, `"Segoe UI"`, Roboto, `"Noto Sans"`, Arial, `"Times New Roman"`), so an offline page does not mix fonts inside a word.
- Load only the weights used. The templates use 400, 500 and 600 in sans and 400 and 600 in serif.
- Update the Google Fonts `<link>` to match, or delete it and self-host with `@font-face` and `font-display: swap`. For a page that must work offline, delete the link: the system stack is already acceptable.
- When the display face changes, revisit `--weight-head` and `--tracking-head`. A high-contrast serif wants weight 400 to 500 and tracking near zero; a grotesque wants 600 and about -0.015em. Never tighter than -0.02em with Vietnamese.
- Keep `--leading-tight` at 1.15 or more.

## 6. Shape, density and the small voices

One decision each, applied everywhere:

- **Radius.** `--radius-s` and `--radius-m`. Zero reads as editorial or institutional, 4 to 8px as product, 12px and up as consumer and friendly. Do not mix square panels with pill buttons unless the pill is the one deliberate exception (the portfolio's filter).
- **Density.** For an app, body text at 14px and `--control` at 2.5rem are already set in the dashboard. For a marketing page, widen `--space-9`. Change the tokens, not individual paddings.
- **Dividers.** The templates use hairlines. To switch to space-only, set `--line` to the ground colour and raise section spacing; to switch to bands, alternate `--bg` and `--sunken`. Pick one language.
- **Button voice.** The default is one solid ink button and one quiet outlined button. Alternatives: accent-filled primary (`background: var(--accent); color: var(--accent-ink)`), or a typographic link as the only action on a document-like page.
- **Container.** `--container` at 72rem suits most pages. An essay wants 44rem; a dense dashboard wants none.

## 7. Pictures

Each `.slot` says what it wants and at what ratio. Replace it with:

```html
<img src="book-open.jpg" alt="A paperback open flat on a wooden table, text in two columns"
     width="1680" height="720" loading="lazy" decoding="async">
```

- Always give `width` and `height` so the layout does not jump, and write `alt` that says what is in the picture. A purely decorative image takes `alt=""`.
- The hero image is not lazy-loaded.
- Use the user's own pictures. If they have none, cut the section or change the shape to one that runs on type and facts; do not fill slots with stock people or generated product shots presented as real.
- For a product with no capture, build the real interface in HTML inside the frame rather than drawing a vague imitation of one.
- One wide picture carries more than six small ones. Never three equal frames in a row.

## 8. Three worked adaptations

**Landing page to a neighbourhood restaurant.** Job: book. Material: twelve photographs, the menu, hours, address. Hero becomes a poster: one photograph full-bleed, the name and "Book a table" on its calm side. Cut the steps, the spec table and the specimen band. The menu takes second place as rows with prices (the steps markup with the counter removed). One more photograph. Hours and address as a `<dl>` in a band. Close on booking again. Tokens from the room: its wall colour as ground tint, one accent from the signage. Serif display. Result shares only the nav and footer skeleton with the template.

**Dashboard to a support queue.** Job: operate, clear tickets. Cut the chart. The stat strip keeps two numbers: waiting now, and oldest wait, each against a target. "Needs attention" becomes the real list of breached tickets. Table columns become subject, requester, waiting since, assignee; default sort is longest waiting first. The primary action is "Take next". The empty state of the table is the goal ("Queue is clear") and gets the best line on the screen. Layout and controls stay as shipped, as they should on a working screen; identity comes from the palette on the rail and one move (waiting time drawn as a bar that fills toward the target).

**Form to a pricing page.** Job: sign up. The choice rows become two plans with real prices and a monthly and yearly switch (a segmented control from the dashboard that rewrites the prices in place). The fields shrink to email only. The summary panel becomes "What you get" for the chosen plan and updates with the choice. Below, a comparison table from the landing page's spec section, then billing questions. The reference sheet is deleted.

## 9. Porting into a framework

The templates are plain HTML so they can be read and tested anywhere. To move one into a project:

| Template part | Becomes |
| --- | --- |
| The token block | The global stylesheet (`globals.css`, `app.css`), unchanged |
| The reset and shared classes | The same global file, or the framework's base layer |
| Each `<section>` | One component, taking its content as props or children |
| Page-level CSS | A stylesheet or CSS module per component, still using only the tokens |
| State attributes (`aria-invalid`, `aria-busy`, `data-state`) | Set from component state; the CSS does not change |
| Inline scripts | Event handlers and state; the deck's key handling becomes one effect on the document |
| The Google Fonts link | The framework's font loader, with the Vietnamese subset requested explicitly where it asks for subsets |

With a utility-class system, expose the tokens to it (as theme values that read the CSS variables) rather than translating them to literals, so both themes keep working. Token architecture is `design-tokens`' subject; component and state patterns for React are `react-patterns`'.

Keep the port honest: after moving, run the same screenshots and the same keyboard walk as for the single file.

## 10. Is it adapted? Six checks

1. **Thumbnail.** Beside the original template at about 300px wide, it reads as a different page, not a recolour.
2. **Name covered.** With the brand name hidden, someone could still tell what kind of subject this is from the first screen.
3. **Swap.** The headline could not be moved to a competitor's page.
4. **Section order.** You can say why each section sits where it does.
5. **Sample content.** `check-page.mjs --ship` reports nothing left.
6. **Read aloud.** No heading, button or message sounds like it came with the template.

If the page fails the first two, the problem is in sections 2 and 3 of this file, not in the palette.
