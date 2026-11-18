# Page structures

A catalogue of page shapes that can be built from `assets/base.css` and the parts in the six templates. Read it when no shipped template fits the job, when a template fits but its section order does not, or when two pages for the same user must not look alike.

This is a vocabulary, not a menu. Decide what the page has to do and what material exists, sketch the order of sections, and then find the name here for what you sketched. Picking a name first and filling it in is how every page ends up as the same three shapes.

## Contents

1. Six choices that make a page's fingerprint
2. The first screen: eight postures
3. Section compositions
4. Structure by the visitor's job
5. Persuade: landing page shapes
6. Operate: app screens
7. Read: documents
8. Present: decks and one-pagers
9. Collect: forms, pricing, checkout
10. Index: lists of things
11. Navigation, footers and how pages end
12. Picking between candidates

## 1. Six choices that make a page's fingerprint

Two pages look like different sites when they differ on at least three of these. Make one choice per axis and hold it for the whole page.

| Axis | Options |
| --- | --- |
| Heading placement | Above the content, left-aligned. In a left column beside the content. Centred display. Resting at the bottom of a tall field. Over a picture. Sticky while content scrolls. Numbered by structure (a real ordered list). Inline, growing out of the prose |
| Body composition | Single column. Wide column with a narrow margin for notes. Asymmetric spans on a grid (5 and 7, 4 and 8). Three equal columns for reference density. A measure-width column that pictures and quotes break out of |
| Divider language | Hairline rules. Empty space only. A change of ground colour. A double rule. An ornament. Choose one and vary its weight by seam; the same rule at the same gap everywhere is what makes a page look stamped |
| Button voice | One solid primary. Outlined. An underlined word. Oversized solid. A form field as the action |
| Image treatment | Full-bleed. Cropped to the grid. Inline with text. In the margin. None |
| Reveal | None. One orchestrated fade on load. Anything further belongs to `motion-craft` |

The choices have to come from the same world. A justified, newspaper-like body wants a typographic link as its action, not an oversized pill.

## 2. The first screen: eight postures

Text beside a picture is the most common generated hero. Take it only when the picture is the strongest thing the page has.

| Posture | Height | What it holds | Fits |
| --- | --- | --- | --- |
| Split | Fills the screen under the nav | Text on five or six of twelve columns, a visual on the rest, centres aligned | A product with a strong real capture or photograph |
| Stage | Fills the screen | Text on five columns, a visual on seven that may run off the outer edge | A visual that deserves more than half |
| Banner | Half to 60% of the screen | A short head and one line; the first section is visible above the fold | Reference, docs, utilities, hubs |
| Ledge | Fills the screen | A tall field above, the headline resting at the base | Title pages, events, a deck's opening slide |
| Column | Fills the screen | One centred column of 44 characters or fewer, the headline larger than usual | Manifestos, letters, waitlists |
| Poster | The full viewport | A full-bleed photograph, text on its calmest area with room around it | Places, food, fashion, film |
| Counter | Fills the screen | The action is the visual: an estimator, a booking picker, a buy box, the subscribe field with a sample issue | Any page where the visitor can start acting at once (this is `landing.html`) |
| Index | Fills the screen | The list is the visual: the lineup, the menu, the issues, the projects, with a small head above | Pages whose list is the reason to come (this is `portfolio.html`) |

Rules that hold for all of them: the space under the hero content is equal to or a little more than the space above it; spare height goes to a larger visual or larger type, never to more copy; a hero visual is at least half the screen tall; with no visual, the headline grows to fill eight to twelve columns or the posture becomes a Banner. Below about 60rem every posture collapses to its content's height.

## 3. Section compositions

Layouts, not components. A page uses three to six different ones and never the same one twice in a row.

| Composition | What it is | Numbers |
| --- | --- | --- |
| Split | A text block beside a visual | Visual at least 440px tall; change the ratio between two splits; mirror at most once |
| Showcase | A head, then one visual across the full width, at most two smaller ones beneath | Wide visual 16:9 to 21:9; the two beneath at 2 to 1, never three equal frames |
| Grid | Three or four like items across | Only for things that are truly alike (plans, products, rooms); each cell carries a picture, a large figure or a title big enough to hold it |
| Bento | Four to six tiles in mixed spans, one clearly the lead | Rows 280 to 360px; at least two tiles hold a visual |
| Rows | Full-width rows parted by hairlines, title on the left, detail on the right | Three to seven rows, 72 to 120px each; a head may sit in a left column beside them |
| Table | A real table | Four to eight rows; the column that names the row is one step heavier; numerals tabular |
| Figures | Three or four numbers large, labels beneath | Only numbers the user supplied; parted by vertical hairlines, not boxed |
| Steps | An ordered list of stages | Only for a process the visitor really goes through; numerals from a counter |
| Statement | One sentence at section-head size or larger | Eight to ten columns wide, two or three lines, once a page |
| Band | A change of ground from edge to edge holding the next thing to do | At most two a page; set `--focus` for the new ground |
| Form | Fields on six or seven columns beside a head and a few facts | Inputs 44 to 56px tall, one primary action |
| Rail | A horizontal run past the container edge | Five or more items, the next one cut by the edge, scrollable by touch and keyboard |
| Pinned | One visual held sticky while short panels scroll past it | Three or four panels; static below 60rem |
| Switcher | One area with two to five states behind a segmented control | Every state real; the first visible without script |
| Index | A dense list of items with their facts in columns | Six to twenty rows, the lead row larger |
| Schedule | Time against place or day | Only for times a visitor plans around; mark the current or next slot |
| Offer | The thing for sale with options, price, action and one line of terms | Often the hero on a page that sells one thing |

A section has mass or it is not a section: a visual at least 360px tall, a set of three or more items, a table or list of three or more rows, a working control, or a statement at display size. A heading and a paragraph alone is a heading block waiting for its content.

Below 60rem everything stacks in reading order: head, then body; a split's visual after its text; a grid two across, then one; a rail stays a rail; a pinned pair unpins.

## 4. Structure by the visitor's job

The job sets where the action lives, which sections belong, and how the page ends. The industry only dresses it.

| Job | Where the action sits | Sections that belong | Ends on |
| --- | --- | --- | --- |
| Subscribe (newsletter, waitlist, podcast) | In the hero; often it is the hero: name, one line, the field | A sample issue set as it arrives, who writes it, the archive as a dated index | A second field, or the archive |
| Book (restaurant, class, clinic) | A picker or the next free times, in the nav and hero, repeated beside the menu or timetable | The room or the food as a photograph, the menu or timetable, how to find it, hours and address | Hours, address and booking again |
| Visit (shop, gallery, venue) | Today's hours and the address, in the nav or hero | What is on now, what is coming as dated rows, getting there | Visit information, or the list for what is next |
| Attend (event, conference, race) | Tickets in the nav from the first screen; the date and place are the headline | Lineup or speakers with names set large, days as a schedule, ticket tiers with prices, venue and travel, questions | Tickets again |
| Buy (a physical product) | The product with price and options, often as the hero; a sticky bar with the price | The range, the product in use, how it is made, delivery and guarantee as plain facts | The offer again, or the guarantee |
| Try (app, game, desktop tool) | Store or download buttons directly under the head | The main screen captured from the product, features as named moments shown on screen, platforms | The download again beside one last screen |
| Sign up (software, API, developer tool) | Start free in the nav and hero, terms in one line beneath; for a developer tool the install command can be the action | The product at work, what it does, a code sample, the pricing table, questions | The action again in a short band, never a newsletter |
| Hire (studio, freelancer) | A plain contact in the nav and once after the work | The work as the page, one project opened as a case, what the studio does, where it is | Contact details |
| Join (club, community) | Join, or "your first visit", in the hero | What a session is like, when and where, membership options as priced rows, first-visit guidance | The first visit or the options |
| Listen or watch (band, film, publication) | The new release with its play or order buttons | The release with its contents, dates as rows with ticket links, earlier work as covers | Dates, or more of the catalogue |

In every job: the nav carries the job's own verb (Book, Tickets, Shop, Start free), the hero shows the thing itself, and proof comes in the category's own form (a menu, a lineup, a capture) rather than a band of numbers.

When a section's content would be facts nobody gave (a lineup, a tour, reviews), it is one line and a slot, or it waits.

## 5. Persuade: landing page shapes

Each entry: what it is, when it fits, the section order, what to start from, what to watch.

**Action-first (Counter).** The working control is the hero. Fits any offer where the visitor can begin immediately: a quote, a booking, a search. Order: nav, head beside the control, how it goes (rows), one wide picture, spec table, questions, close. Start from `landing.html` as shipped. Watch: the control must really work, or be removed.

**Workbench.** Real product captures are the content and captions replace marketing copy. Fits developer tools and apps with a strong interface. Order: banner hero with the install or start action, capture one with a two-line caption, capture two, a code or command sample, pricing, close. Start from `landing.html`: replace the estimator with a capture, turn the showcase into the spine. Watch: needs real captures; never a styled imitation of the interface presented as a screenshot.

**Spec sheet.** The numbers the product ships with are the pitch. Fits infrastructure, hardware, anything bought on limits and formats. Order: banner hero, the spec table promoted to second place, one worked example, comparison with the way it is done today (row by row, no scores), price, questions. Start from `landing.html`: move the table up, cut the showcase. Watch: only real limits.

**Stat-led.** One figure the user supplied is the hero, with the sentence that says what it means; everything after supports or qualifies it. Fits fintech, performance tools, campaigns. Start from `deck.html`'s figure slide scaled to a hero, then rows and a table. Watch: with no supplied figure this shape does not exist.

**Bento.** Tiles of mixed size, each a feature, a figure or a picture the user gave. Fits a product with many small real capabilities. Order: split or banner hero, the bento with one lead tile, a statement, pricing, questions, close. Start from `base.css`; the dashboard's panel grid is the nearest part. Watch: uniform tiles turn it into the three-card row; without real content per tile, use rows.

**Narrative workflow.** Numbered stages follow the customer through time. Fits services with a real process (print, build, onboard). Order: hero, stage one to four as a vertical run with a visual per stage on a fixed side, what you get at the end, price, close. Start from `landing.html`: expand the steps into the spine. Watch: only for a process the visitor actually goes through.

**Long document.** The page reads as a memo or letter about the product; continuous prose with inline heads and no marketing sections. Fits considered purchases, founder-led products, anything whose buyers read. Start from `article.html` without the rail. Watch: the writing has to carry it; use `plain-writing`.

**Letter.** First person, opens with a greeting, ends with a sign-off and a date. Fits a launch note, a personal product, a fundraising page. Start from `article.html`, column posture, colophon footer.

**Manifesto.** Large statements, one per screen, tell the reader what to believe before what to buy. Fits causes, campaigns, opinionated tools. Start from `deck.html`'s statement and break slides set as a scrolling page (the deck already does this without script). Watch: three statements at most before something concrete.

**Conversational FAQ.** The whole page is bold questions and direct answers. Fits products whose buyers arrive with objections, and help-led pricing. Start from `landing.html`'s questions section promoted to the spine, each group under a plain head. Watch: questions must be ones people ask; "Why are we the best?" is not one.

**Photographic.** One large picture per fold, text as small annotation. Fits food, places, fashion, objects. Order: poster hero, picture with caption, the menu or range as rows, picture, practical facts, close. Start from `portfolio.html`'s case section. Watch: needs real photographs; stock faces and empty frames sink it.

**Quote-led.** A quotation the user supplied, with its attribution, is the hero. Fits books, films, services with one remarkable endorsement. Watch: verbatim and attributed, or not at all.

**Split studio.** Every block divides the screen, claim on one side, proof on the other, with the proof keeping its side. Fits agencies and products where each claim has a matching artefact. Watch: vary the ratio row to row so it does not zigzag.

**Feature stack (pinned).** A sticky left column holds the heading while captures change on the right. Fits a product tour of three or four states. Watch: static below 60rem; each panel must change what the visual shows.

**Comparison.** The product beside the alternative, row by row. Fits switching offers. Order: banner hero stating the switch, the comparison table, a migration example, price, questions. Start from `deck.html`'s table slide and `landing.html`'s spec section. Watch: honest rows, including one the alternative wins.

**Pricing-led.** The price is the pitch. Order: banner hero with the price in it, the plans, what each includes as a table, questions about billing, close. Start from `form.html`'s choice rows and `landing.html`'s table (see section 9).

**Event.** The date and place are the headline. Order: ledge hero with date, place and tickets, lineup as an index, schedule by day, ticket tiers, venue and travel, questions, tickets again. Start from `portfolio.html` (the index) plus `form.html`'s choice rows for tiers.

**Waitlist or coming soon.** One screen: name, one line, the field, and one honest sentence about when. Start from `form.html` reduced to a single field in a column posture. Watch: say what happens after signing up.

**Download (app page).** Order: head with store buttons directly beneath, the main screen, three named moments shown on screen, platforms and requirements, the buttons again. Watch: device frames only around real captures.

## 6. Operate: app screens

On these the layout and controls stay conventional. Start every one from `dashboard.html` and keep its rail, page header, filter bar, table and state patterns.

**Overview.** What `dashboard.html` is: a stat strip, one chart, small panels, the main table. Fits the landing screen of a tool. Watch: every number needs a comparison or a target, or it is decoration; a chart needs a title that names the measure and the period.

**Table workbench.** The table is the screen: filters above, selection with bulk actions, sort, pagination, a row action. Cut the stat strip and panels from `dashboard.html`. Order: page header with the primary action, filter bar, table, pagination. Watch: the empty state names the filter that caused it and offers a way out.

**List and detail.** A list on the left (about 20 to 24rem), the selected record on the right. Fits mail, tickets, logs. On phones the list and detail become separate screens with a back control. Watch: keep the selection visible and the list scroll position stable.

**Record page.** One entity: a header with its name, status and actions, a `<dl>` of facts, tabs or sections for related lists, an activity log. Build from the page header, the portfolio's facts list, and the table.

**Queue or inbox.** Items waiting for a decision, oldest or most urgent first, each with its one or two actions inline. Fits approvals and moderation. Watch: show the count and what "done" looks like; the empty state is the goal, so make it a good one.

**Board.** Columns by status with cards that move. Fits small numbers of items in flow. Watch: must also work without drag (a status menu on each card); beyond about fifty cards a table serves better.

**Settings.** A section list on the left or top, one form per section, each with its own save. Build from `form.html`'s fields inside `dashboard.html`'s shell. Watch: destructive actions sit apart, last, with a confirmation that names what is lost.

**Wizard.** One decision per step, a visible step list, back always available, a review step before the commit. Build from `form.html`, one fieldset per step, the summary panel kept visible. Watch: three to six steps; keep answers when going back.

**Editor with inspector.** A canvas in the centre, tools on one side, properties on the other. Watch: panels collapse; on phones the inspector becomes a sheet.

**Search results.** A query field that keeps its text, a result count, facets, and results as rows with the matching text shown. Build from the filter bar and the portfolio index.

**First run.** The same screen as normal use with its empty states doing the teaching: each panel says what will appear and offers the one action that fills it. Prefer this to a separate tour.

**Sign in.** One column, one form, the product name, a way to recover access. Build from `form.html`. Watch: errors do not reveal which half was wrong; do not block paste in the password field.

States every screen needs before it is done: loading (keep the layout, pulse the content), empty (first use and filtered to nothing are different messages), error (what happened, what was kept, what to do), partial data, and permission denied. Reviewing those belongs to `ui-audit`.

## 7. Read: documents

Start from `article.html`. The reading column stays calm at 60 to 75 characters; the frame carries the identity.

**Article or essay.** Title, standfirst, byline, body, footnotes. Delete the rail for anything under about 1,500 words.

**Documentation page.** Top bar with product and version, section tree on the left, contents rail on the right at wide sizes, previous and next at the foot. In `article.html` the single rail is the page contents; add the section tree as a second `nav` in the left column and move the contents to the right when the docs have more than one level. Watch: every code block has a language and can be copied; every page answers "where am I" and "what next".

**Reference (API or CLI).** Three panes at wide sizes: tree, description, example. Each entry: name, one-line purpose, signature, parameters as a table, one example, errors. Watch: consistent order in every entry so readers can scan.

**Tutorial.** A numbered path with a stated result, prerequisites up front, one action per step, and what the reader should see after each. Build from the article with an ordered list as the spine.

**Changelog.** Dated entries, newest first, each a version, a date and grouped changes. Build from the portfolio index for the list and the article for an entry. Watch: real dates, real versions.

**Help centre or FAQ.** Search first, then questions grouped by task. Build from the landing page's questions section and the filter bar.

**Report.** A document with figures: summary first with the two or three findings, then sections each led by a chart whose title states the finding, method at the end. Build from the article plus the dashboard's chart and stat strip; keep the article's print stylesheet. Watch: sample data must be marked; state the source and the period under every chart.

**Comparison or review.** A verdict up front, a table of the options, a section per criterion. Build from the article plus a table.

**Glossary or index page.** An alphabet bar, terms as a `<dl>`, each term linkable. Build from the article.

**README-style one-pager.** What it is in one sentence, install, the smallest working example, options as a table, licence. Build from the article without rail or byline.

## 8. Present: decks and one-pagers

Start from `deck.html`. Decide first whether the deck will be presented (few words, the speaker carries it) or read alone (each slide must stand without a voice); a read-alone deck can hold three times the text and should be printed to PDF.

Slide layouts shipped: title, statement, list, split with chart, single figure, table, full-bleed image, code, section break, close. Others to build from the same parts: timeline (the list layout with dates in the first column), before and after (the split layout with two matching panels), agenda with progress (the list layout with the current item marked), quotation (the statement layout, only with a real attributed quote), appendix (the table layout at a smaller size).

| Deck | Order |
| --- | --- |
| Proposal or decision | Title, the claim, what to decide, evidence (one chart per slide), the option table, cost and risk, the ask |
| Status or review | Title, the one-line state, what changed since last time, numbers against target, problems with owners, next period, decisions needed |
| Teaching | Title, what you will be able to do, one concept per slide with one example each, a worked case, recap, where to go next |
| Pitch | Title, the problem as the audience feels it, what exists today and why it fails, the product shown working, evidence, the model, the ask |

Rules worth holding: one idea per slide; the slide title is a sentence that states the point; on a presented deck stay under about forty words a slide and never smaller than one-thirtieth of the slide height for body text (24px on a 720px-tall slide); one chart per slide with its conclusion as the title; change layout at least every third slide; end on the ask or the decision, not on a thank-you.

**One-pager for print.** A single A4 or Letter page: title, three or four blocks, one figure. Build from the article with `@page` set to the paper size and a two-column grid; check it in print preview, not on screen.

## 9. Collect: forms, pricing, checkout

Start from `form.html`.

**Single form.** What `form.html` is. One column of fields (two short fields may share a row), labels above, one primary action, a summary beside it when choices change a total.

**Pricing page.** Keep `form.html`'s choice rows as the plan chooser, or set two or three plans as a table with the plan names as columns and what is included as rows. Order: head with the price in it, plans, the comparison table, billing questions, close. Rules: show the actual price; two or three plans, four at most; mark one as the usual choice only if it is; a monthly and yearly switch changes real numbers in place; "Contact sales" on every plan tells buyers the price is negotiable against them. Use rows or a table before reaching for three cards.

**Checkout.** Order summary always visible, fields in the order people know them (contact, delivery, payment), totals that update, one action that says what happens ("Pay $85"). Build from the form's grid and summary. Watch: never clear the form on error.

**Multi-step.** See Wizard in section 6.

**Contact or enquiry.** Three or four fields at most, with the direct address beside it for people who prefer email.

**Survey.** One question per screen for short ones, grouped pages for long ones, progress shown as "3 of 8". Build from the fieldset and choice rows.

Form rules kept from the template: every control has a visible label; mark the optional fields when most are required; hint text under the field, tied with `aria-describedby`; validate on leaving a field and on submit, not on each keystroke; the message says how to fix it; disabled controls say why; the submit button shows a busy state and cannot fire twice; success repeats what was submitted.

## 10. Index: lists of things

Start from `portfolio.html`.

**Work index.** What `portfolio.html` is: rows with title, client, kind, year.

**Portfolio grid.** Project tiles with pictures, filterable. Use only with real pictures at a consistent ratio; two or three across, the first one larger.

**Catalogue.** A uniform grid of variations of one kind of thing (products, typefaces, palettes), each with its picture, name and price or key fact. Uniformity is right here because the items really are alike.

**Directory or marketplace.** Search and facets above, results as rows or tiles, a count, sort. Build from the dashboard's filter bar over the portfolio's index.

**Link list.** The whole page is a short list of destinations, set large. Fits personal pages and hubs.

**Hub.** Several ways into the same collection: featured, latest, by category, by person. Each surface is a different composition (one large item, a rail, an index, a grid) so they do not read as four copies.

**Archive.** Issues or episodes by date, newest first, grouped by year, each with its number, title and one line. The lead row is the latest and is set larger.

## 11. Navigation, footers and how pages end

Navigation is one line, 56 to 80px tall, sized to the real destinations. Variants: wordmark and action at opposite edges; a masthead (a large centred wordmark over a rule); a heavy full-width bar; a search-led bar; a three-part bar only when there are four or more real destinations. A side rail belongs to apps and documentation.

Footers, 200 to 400px: a mast (the wordmark large over the links); a statement (one closing sentence large, links beneath); a colophon (credits and address as one paragraph, right for letters and documents); index columns only for a site with a real sitemap. A footer is not the place for a second marketing section.

How pages end, in the order real sites use them: the hero's action again in a short band; practical details (hours, address, contacts); more of the catalogue (archive, new arrivals, more work); a short trust tail (a guarantee, press or awards the user supplied); a mailing list, only for things that recur. An email field is not a default ending.

## 12. Picking between candidates

1. Read the material inventory first. A shape built on captures or figures needs them; with neither, choose a shape that runs on type and facts (long document, spec sheet, FAQ, index).
2. Note words in the brief that point at a shape: "data heavy", "tell the story", "a list of", "many small features", "a note from".
3. Take three candidates from different families (grid-led, document-led, poster-led, product-led), not three near-twins.

| The brief is about | Candidates |
| --- | --- |
| A SaaS or platform launch | Workbench, bento, spec sheet |
| Docs, CLI, SDK, open source | Workbench, long document, README one-pager |
| A shop or product | Catalogue, photographic, action-first with an offer |
| An agency, studio or portfolio | Work index, split studio, portfolio grid |
| A personal page | Long document, letter, link list |
| A restaurant, café or bar | Photographic, long document, catalogue (the menu) |
| Fintech or payments | Stat-led, workbench, long document |
| A cause or campaign | Manifesto, quote-led, stat-led |
| A publication or foundry | Archive, long document, catalogue |
| A conference or event | Event, manifesto, photographic |
| No signal at all | Action-first, long document, work index |

4. If the user already has pages built from one shape, pick the candidate furthest from it.
5. State the pick in one line ("spec sheet: banner hero, table second, no showcase") so the next step and the next person can see what was intended.
