# Slide craft

A good deck can be followed by reading its titles alone, shows one idea per slide in a form the back row can read, and looks like one object from the first slide to the last. Decks fail in three usual ways: the slides are the speaker's script, so the room reads ahead and stops listening; the titles are labels ("Results", "Kết quả"), so nobody can say afterwards what the deck argued; and each slide is laid out on its own, so titles jump and sizes drift, and the deck looks unprepared.

This skill owns the method and ships a strict deck to build in: `assets/deck.html`, twelve layouts on one grid. The generic deck starter in `page-templates` is a looser first file with other layouts (list, code); use this one whenever the deck will be presented or sent to someone who matters. Sentence-level wording belongs to `plain-writing`.

## Workflow

### 1. Intake: five lines before anything else

Write these down in the reply. They decide the slide count, the amount of text and the last slide.

```
Audience  ban điều hành, 6 người; biết dự án, không biết số liệu quý; phải duyệt ngân sách
Setting   presented live in a room, 15 minutes plus questions
Slides    15 min / 1.5 = 10 content slides, plus cover and 2 dividers = 13
Takeaway  đặt lịch trực tuyến đã là kênh chính, cần mở rộng trước Tết
Ask       duyệt 1,2 tỷ đồng, hai nhân sự, danh sách 12 phòng khám
```

- **Audience.** Who they are, what they already know, what they care about, and what they must decide or do afterwards. A deck for engineers and a deck for a director on the same project share almost no slides.
- **Setting.** Presented in a room, presented on a call, or sent to be read alone. This sets the word budget in step 3, because a slide with a speaker needs only the claim, and a slide without one has to carry the explanation itself.
- **Slide count.** One content slide per 1 to 2 minutes of talking time: minutes divided by 1.5, after taking out time for questions. Cover, dividers and the closing slide come on top and cost about 20 seconds each. A deck that is sent has no clock; hold it to what can be read in 5 to 10 minutes, about 10 to 20 slides.
- **Takeaway.** The one sentence they should repeat to a colleague the next day. If it cannot be written, the deck is not ready to be designed.
- **Ask.** What you want from them, with a number and a date. An update with no ask still ends on "what happens next".

If the audience or the setting is unknown, ask once, in one message. If nobody can answer, state the assumption in the first line of the reply ("Assuming a live 15-minute review for managers who know the project") so the user can correct it with one word. Never invent the facts: a number, name, quote or date that was not supplied is left as a visible blank and listed in the hand-over.

### 2. Storyline before any slide

Choose one structure and write the title of every slide before opening the template.

| Structure | Use when | Order |
| --- | --- | --- |
| Situation, complication, resolution | a proposal or recommendation to someone senior | what is true, what changed or hurts, what to do |
| Problem, solution, proof, ask | a pitch to an investor, client or sponsor | the pain, the answer, evidence it works, what you need |
| What, so what, now what | a project, quarterly or status review | results, what they mean, decisions and next steps |
| Chronological review | a retrospective, incident review, case study | before, turning points in order, after, lessons |
| Teach, show, practise | a lecture, training session, technical talk | the concept, a worked example, the audience tries it |

Each title is a full sentence that makes a claim: "Load time doubled in six releases", not "Performance". A claim can be wrong, which is what makes it worth a slide; a label cannot.

Then run the **ghost-deck test**: read only the titles, in order. They must give the whole argument, with no gap and no two titles saying the same thing. Fix the outline until they do. Show the outline to the user before building when the deck is over about 8 slides, because moving a title costs nothing and moving a finished slide costs a rebuild. Read `references/storylines.md` for a filled outline of each structure in Vietnamese, opening and closing slides, cutting a deck to half the time, and turning a document or report into slides.

### 3. One slide, one idea, inside a word budget

Count words. The numbers are for English; Vietnamese writes each syllable as a word, so it gets 1.5 times as many.

| | Presented (room or call) | Sent to be read alone |
| --- | --- | --- |
| Title | 10 words (vi 15), two lines at most | the same |
| Body, excluding the title, chart labels, small tables and notes | 30 words (vi 45) | 75 words (vi 110) |
| One block of text (paragraph or list item) | 25 words (vi 38) | 40 words (vi 60) |
| List items | 4, never nested | 4, never nested |
| Table | 5 rows by 4 columns | the same; larger goes to an appendix |

No full paragraphs on a presented slide, and no slide that is a title over six bullets: that slide is a page of notes. When content does not fit, do one of three things, in this order of preference:

1. **Turn it into a figure.** Three bullets about growth become one chart; a list of steps becomes a timeline; "much faster" becomes the number.
2. **Split it.** Two ideas are two slides. Slides are free; attention is not.
3. **Move it out.** What the speaker will say goes into the notes. Detail someone may ask about goes on an appendix slide after the closing slide.

Never shrink the type to make it fit. A slide that needs smaller type has too much on it.

### 4. Choose the layout by the slide's job

The deck has twelve layouts and no others. Pick by what the slide must do.

| The slide must | Layout | Class |
| --- | --- | --- |
| Say what this is, for whom, when | Title | `slide--title` |
| Mark a new part of the talk | Section divider | `slide--section` |
| Land one sentence | Statement | `slide--statement` |
| Make one number unforgettable | Big number | `slide--number` |
| Report two or three measures | Key figures | `slide--figures` |
| Show a trend or a difference in data | Chart, finding as title | `slide--chart` |
| Set two options or two states side by side | Comparison | `slide--compare` |
| Show order in time or steps | Process or timeline | `slide--process` |
| Show the real thing | Image with caption | `slide--image` |
| Bring in someone else's voice | Quote | `slide--quote` |
| Give exact values people will look up | Table, kept small | `slide--table` |
| Ask for the decision | Closing with the ask | `slide--close` |

A layout is used the same way every time it appears: the same element in the same place at the same size. If a slide seems to need a thirteenth layout, it usually holds two ideas; split it. Read `references/layouts.md` when building or editing slides: it has each layout's job, word budget, the HTML to copy and the ways it goes wrong.

### 5. Hold the system

Copy `assets/deck.html` and replace its content. Its numbers, on a 1920 by 1080 slide:

- **Grid and margins.** 120px left and right, 88px top, 128px bottom. Nothing but a full-bleed picture crosses them.
- **Fixed rows.** Section label at y 88, title at y 140, body from y 340 whether the title takes one line or two, and figures, columns, steps, tables and asks all hang from one rule at y 436. Flipping through the deck, nothing jumps.
- **Type.** Two families (a display serif for titles and numbers, a sans for everything else). Six sizes, each about 1.4 times the last: label 24, body 32, lead 44, title 64, display 96, figure 144, and one oversize number at 480 on at most one or two slides. At most four sizes on any slide. Nothing under 24px, which is 12pt on a standard slide and the smallest that reads from the back of a meeting room.
- **Colour.** Two inks and one accent. The accent has one meaning in the whole deck: the thing on this slide to look at. A series keeps its colour on every chart.
- **Ground.** Light for content; the dark ground is kept for the cover, dividers and the closing slide, so a dark slide always means the talk is turning.
- **Chrome.** Section label top left, deck name bottom left, slide number bottom right, on every slide but the cover.
- **Rhythm.** Follow a dense slide (table, comparison) with a light one (number, statement, quote). In a deck over about 10 slides, put a section divider every 3 to 6 slides.

Change colours and fonts only in the token block at the top of the file, never on one slide. Read `references/system-and-export.md` when retheming, changing fonts (they must cover Vietnamese), drawing a chart, placing images, or when the user wants PowerPoint or Google Slides: it maps this system to a slide master, and states that producing the .pptx file itself needs a pptx tool or skill and is outside this skill.

### 6. Data and pictures

- One message per chart, and the title states it: "Lượt đặt trực tuyến tăng gấp đôi sau khi có nhắc lịch qua Zalo", not "Lượt đặt theo tháng".
- Remove gridlines, legends, borders and the value axis where end labels can replace it. Label each line or bar directly, so nobody has to look back and forth.
- Colour the one series that carries the message with the accent and draw the rest in grey.
- Round numbers to what the audience will remember: 38.300, not 38.297; "gần một nửa", not 47,1%.
- When a single number is the point, give it its own slide at the oversize size with one sentence of meaning.
- A picture is full-bleed or sits in the one frame the deck uses, every time. No clip art, no decorative icons, no picture that only fills space.
- A diagram has at most 5 to 7 boxes. More than that is a document; send it to `report-craft` and show one zoomed part.

### 7. Motion

A deck needs almost none. Use one transition for the whole deck (the template fades in 200ms) and no entrance animation that makes the room wait for the content. Use a build (`data-step="1"`, `"2"` in the template) only when the speaker needs the audience to see steps one at a time: a timeline, an argument in stages. A deck that is sent has no builds. Anything beyond this belongs to `motion-craft`.

### 8. Notes and the two kinds of deck

What the presenter says goes in `<aside class="notes">` on each slide: two to four sentences of cue, not a script. Writing the notes is also the test of step 3, because anything you wanted on the slide and can say aloud belongs there.

- **A deck to present** follows the left column of the budget, and is unreadable alone by design. If people will ask for it afterwards, export it with the notes under each slide.
- **A deck to send** follows the right column. Each slide gets one or two sentences under the title that say what the speaker would have said, in the same grid and sizes.

Export to PDF by printing the deck (one 1920 by 1080 page per slide) or with headless Chromium; the commands are in `references/system-and-export.md`.

### 9. Review: the script, then the eyes

1. Run the lint and clear every flag, by fixing the slide or by saying why the flag does not apply:

   ```bash
   node scripts/deck-lint.mjs path/to/deck.html                 # presented deck
   node scripts/deck-lint.mjs path/to/deck.html --mode read     # deck sent to be read
   ```

   `scripts/deck-lint.mjs` is read-only and has no dependencies. It prints one line per slide (number, layout, words in the title, words in the body, list items, title) and flags: no title, title over budget, body over budget, a text block over budget, more than 4 list items, nested lists, a table over 5 by 4, a layout outside the twelve, two neighbouring slides with the same title, and a chart, picture or table whose title is a label. Then it prints the titles alone as the ghost deck, the totals and a talk-time estimate. It takes the language from the `lang` attribute; options `--title-max`, `--title-chars`, `--body-max`, `--para-max`, `--bullets-max`, `--minutes-per-slide`, `--wpm`, `--lang` and `--json` change the budgets and the output. Exit code 1 means at least one flag. It reads text only: it cannot judge whether the story is right, whether a title is true, whether a picture or chart is good, or whether anything overflows, overlaps or lacks contrast. Its label-title check is a guess from length and first word.
2. Read the ghost deck it printed, once more, as the audience.
3. Render every slide at 1920 by 1080 and build a contact sheet (the deck's own overview at `#overview` is one). Look at the sheet for what jumps between slides, then open at least four single slides at full size: the densest, the chart, the big number and the closing slide. Check that nothing overflows or touches the margins, titles sit at the same height, no title runs to three lines, contrast holds on dark slides, and every Vietnamese mark is drawn in the right typeface ("Tổng kết quý III: tăng trưởng, rủi ro và đề xuất" is a good test line).
4. Fix what you saw and render again. Two rounds is normal.
5. Export the PDF and confirm the page count equals the slide count.

Hand over in three or four lines: the file and how to present it (arrow keys, N for notes, O for overview), the slide count against the time, what was assumed, and every blank the user still has to fill.

## Done when

- The five intake lines are written, and any assumption about the audience is stated to the user.
- Every slide title is a claim, and the titles read alone give the argument with no gap and no repeat.
- `scripts/deck-lint.mjs` exits 0 in the right mode, or each remaining flag has a stated reason.
- Every slide uses one of the twelve layouts, and no slide carries its own colour, font or size.
- Every slide was rendered and looked at on a contact sheet and at least four at full size; nothing overflows, positions do not jump, Vietnamese marks are intact.
- The closing slide states the ask or the next step with a number or a date.
- Speaker notes exist for a presented deck; a sent deck reads without them.
- The PDF has as many pages as the deck has slides.
- No invented fact is on a slide; sample content from the template is gone, including the "Dữ liệu mẫu" mark in the footer.
