# UI copy

Words are part of the design, and usually the first place a generated page gives itself away. A beautiful layout carrying "Unlock seamless workflows" is still a template. Write the words before or with the layout, never after it as filler, and hold them to the same standard as spacing: each element does one job, and nothing is there for decoration.

This file covers the words inside an interface. For longer prose (docs, articles, messages) use `plain-writing`.

## Contents

1. Where the words come from
2. Headlines and section heads
3. Supporting text and the word budget
4. Buttons, links and labels
5. Forms and validation
6. Errors
7. Empty, loading and success
8. Confirmation and destructive actions
9. Product UI vocabulary
10. Voice and tone
11. The generated voice, and what to write instead
12. Sample data and missing facts
13. Mechanics
14. Checks

## 1. Where the words come from

Specific copy cannot be invented; it comes from the input. Before writing, list what the brief and the project actually give: the name and what it means, what the thing does in one verb, real numbers, places, dates, prices, the words customers use for it. Write from that list.

- Write as the owner would say it across a counter: their nouns, the verb a customer would use.
- Name things by what users understand, not by how the system is built. People manage notifications, not webhook configuration.
- If the list is thin, write less and plainer. Padding a thin brief with adjectives is how stock copy happens.
- Facts are never inferred. A number, a quote, a customer, a date or a price that was not supplied does not appear.

## 2. Headlines and section heads

**Three tests for any line.** Can the reader picture it? Could it be proven false? Could only this business say it? A line that fails all three ("The platform that grows with you") is filler. "Payroll that files its own tax forms" passes.

**The swap test.** Put a competitor's name above the headline. If it still works, rewrite it with a noun only this subject has.

- **The headline** says what this is and why it matters, in about seven words (50 characters). Specific beats clever: the place, the hour, the material, the result. "Bread out at six, sold out by nine."
- **The sentence under it** says what it is, for whom, and the one difference, in about twelve words. It adds information; it does not restate the headline.
- **Section heads** say what the visitor will see or get ("Two bakes a day", "Every crossing, updated live"), not a category label ("Features", "Our story", "Why choose us").
- **Give headlines different shapes.** A plain sentence. A name with a claim under it. A verb and its object. A question the customer actually asks. Two clipped fragments ("Nine islands. One timetable.") is the shape every model reaches for; use it once at most.
- A pun is a second-draft move, once per page at most.
- Read only the headings, top to bottom. They should tell the page's story on their own.

## 3. Supporting text and the word budget

A marketing page is scanned, not read. Budgets, as defaults:

| Element | Budget |
| --- | --- |
| Headline | 7 words |
| Section head | 6 words |
| Section intro | one line |
| Paragraph | two short sentences |
| List | 4 items, each a short label and one line; past 5 items, a table |
| Any one screen | about 80 words, labels included |
| Whole landing page | about 450 visible words |

- One idea per sentence. Verbs over adjectives.
- A short line beside a longer one gives rhythm; cards of exactly equal length read as generated. Spend words where there is most to say.
- Say each fact once, where it does work. The price in the hero, on every card, in the FAQ and in the footer is an echo, not emphasis.
- No triads of adjectives ("fast, simple, powerful"). One specific claim.
- If the heading already explains the section, the intro adds something new or goes.

Reading pages and product UI have no word budget; they have a clarity one. Use as many words as the task needs and no more.

## 4. Buttons, links and labels

- **A button says what happens when it is pressed:** a verb, and an object where it helps. "Save changes", "Book a table", "Download the report". Not "Submit", "OK", "Continue" (except as the middle of a flow), "Click here".
- **The same action keeps the same name** through the whole flow. A button that says "Publish" leads to a message that says "Published", not "Your post is now live!".
- **Primary and secondary actions differ in meaning,** not only in style. A stock second button beside the primary ("Learn more", "Book a demo") is usually there by habit; remove it unless there is a real second path.
- **Link text makes sense out of context:** "Read the pricing guide", not "here".
- **Labels are nouns in sentence case:** "Email address", "Delivery date". No trailing colon, no all-caps.
- **Navigation** uses one-word or two-word nouns the audience already uses.
- **Tooltips** name the control and, if useful, its shortcut. They do not hold instructions.
- **Sentence case everywhere**: headings, buttons, labels, menus. Title Case Reads As A Template, and all-caps reads as shouting.

## 5. Forms and validation

- The label says what to enter. The helper line answers the question the user would otherwise ask ("We only use this for delivery updates"). The placeholder shows a format or nothing.
- Say requirements before the user fails them: password rules, accepted file types, limits.
- Explain why you are asking only when it is not obvious (a phone number on a newsletter form).
- A validation message says what is wrong and how to fix it, without blame:

| Instead of | Write |
| --- | --- |
| Invalid input | Enter an email address, like name@example.com |
| Error in field | Choose a date after today |
| Password does not meet requirements | Use at least 12 characters |
| Required | Enter your postcode |

- Mark optional fields with the word "optional"; do not rely on an asterisk alone.

## 6. Errors

An error message answers three questions, in this order: what happened, why (when known and useful), and what to do now.

| Instead of | Write |
| --- | --- |
| Oops! Something went wrong | We could not save your changes. Check your connection and try again. |
| Error 403 | You do not have access to this project. Ask its owner to invite you. |
| Upload failed | This file is 48 MB. The limit is 25 MB. |
| Payment declined!! | Your bank declined the card. Try another card or contact your bank. |

- The interface's voice, not a person's: errors do not apologise repeatedly, joke, or exclaim. No "Oops", "Uh oh", "Whoops".
- Never vague about what happened; never promise a cause or a fix the system cannot know.
- Never blame the user ("You entered an invalid...").
- A code or technical detail may follow the message for support, never replace it.
- Take money, privacy, deletion and blocked work seriously. Warmth is fine; humour is not.

## 7. Empty, loading and success

- **Empty** is an invitation, not a mood: what is empty, why it matters or how it fills, and one action. "No invoices yet. Create your first to start getting paid." Distinguish first use from no results ("No crossings match 'Hue'. Clear the search"), from done ("All caught up"), from no access.
- **Loading** names the real operation when the wait is long enough to read: "Importing 240 rows". Never invent progress. Use the ellipsis character for work in progress.
- **Success** is brief and states the outcome: "Changes saved". Mention the next consequence only when it changes what the user should do ("Invite sent. It expires in 7 days").
- Routine success needs no message when the result is visible.

## 8. Confirmation and destructive actions

- Prefer undo to confirmation wherever the action can be reversed.
- When confirmation is needed, the title asks about the specific thing, the body states the consequence, and the buttons name the actions:

```
Delete "Q3 forecast"?
This removes the file for all 6 collaborators. It cannot be undone.
[Cancel]  [Delete file]
```

- Never "Are you sure?" with "Yes" and "No". Never "OK" and "Cancel" for anything consequential.
- State what will be kept as well as what will be lost, when that reassures.

## 9. Product UI vocabulary

- **One word per concept.** If it is a "project" in the sidebar it is not a "workspace" in settings and a "board" in the empty state. Keep a short glossary when the product has more than a few screens.
- **The user's word, not the code's.** "Sign in", not "Authenticate". "Members", not "Principals".
- **Pick one of each pair and keep it:** sign in or log in; delete or remove (delete destroys, remove detaches); edit or change; settings or preferences.
- **Numbers and dates** in the user's locale, with units. Relative times ("3 minutes ago") for the recent, absolute dates beyond a week. Always a time zone when it matters.
- **Counts** agree with their nouns ("1 file", "2 files"); never "1 file(s)".
- **Write whole messages**, not concatenated fragments, so they can be translated and reordered. Leave room for text that is 30 to 40% longer in other languages.
- Status words are consistent and parallel: Draft, Scheduled, Published. Not Draft, Going out soon, Live!.

## 10. Voice and tone

Voice is who is speaking and stays constant. Tone shifts with the moment: lighter on a welcome screen, plain and exact at an error, quiet at a payment.

- Choose the register from the audience, not from a default. The warm, wry, modest, slightly literary voice that every generated page uses is itself a tell. A tax tool is exact. A skate shop is blunt. A hospital is calm and plain.
- Conversational means plain verbs and short sentences. It does not mean chatty.
- Active voice by default. Address the user as "you"; avoid "we" unless the company is genuinely speaking.
- A page never describes its own virtues: honest, thoughtful, carefully, simply, truly. Show the fact that would earn the word.
- For Vietnamese interfaces, choose the form of address deliberately (bạn is the neutral default for consumer products; anh/chị suits formal service) and keep it everywhere; translate idioms rather than words; keep button labels as short verbs ("Lưu", "Đặt bàn", "Tải xuống").

## 11. The generated voice, and what to write instead

| Pattern | Why it fails | Instead |
| --- | --- | --- |
| seamless, effortless, powerful, robust, elevate, unlock, unleash, empower, supercharge, streamline, leverage, cutting-edge, next-generation, world-class, game-changing, revolutionary, reimagine | Each stands in for a fact | The setup steps, the figure, the failure case it handles |
| "In today's fast-paced world", "Say goodbye to", "Look no further", "at your fingertips", "in just a few clicks" | Fits every product | Start with the subject |
| "It's not just X, it's Y"; "Not a tool. A platform."; "rather than", "instead of", "without the" repeated | Defines by contrast because there is nothing positive to state | State what it is, once |
| "Whether you're a freelancer or an enterprise" | Addresses everyone, so no one | Name the actual user |
| "No forms, no waiting, no hassle" | Negation run | One refusal the buyer can check, or none |
| "Join 10,000+ teams", "3x faster", "98% satisfied" | Round, neat, unsourced | Only supplied figures, with unit and source |
| "The result? Three hours back."; "One thing changed: everything." | Staged reveal | Say the result plainly |
| ", ensuring a smooth start", ", making it easy to..." | A participle tacked on to sound complete | End the sentence at the fact |
| landscape, ecosystem, journey, hub, "where X meets Y", "in the heart of" | Dead metaphor | The street, the thing, the step |
| "Lot no. 112", "since 5:40 a.m.", invented founder stories | Detail as decoration | Details from the brief only |
| A wry closing line under every paragraph; a sign-off in the footer | The house joke | End on information |
| "Built for the modern team"; a colon title ("Focus: the app for...") | Stock frame | What it does |
| "Welcome back, Alex!" above a dashboard | Greeting as content | The thing they came to check |
| Em dashes in every sentence; exclamation marks in body text; emoji bullets | Machine rhythm | Commas, colons, full stops; none |
| "This section shows", "Below you'll find", "Here are three reasons" | The page describing itself | Show it |

Removing a pattern and reaching for its neighbour keeps the habit. If "not X but Y" becomes "rather than X", count them together and state the positive.

## 12. Sample data and missing facts

- Sample data inside a product mock reads as sample data: example.com addresses, plausible round amounts, names that fit the product's place and are not the stock cast (no Jane Doe, John Smith, Sarah Chen, Acme, Globex, Nexus).
- Sample totals add up and dates run in order; careless sample data makes the real product look careless.
- A missing fact (venue, date, price) is shown as a clear blank in muted ink ("Venue to be announced") or left out, at most two on a page, and listed in the handover. A row that would hold only a missing fact is cut.
- A link with no destination yet points to the most relevant section of the same page, and the handover asks for the URL. Never invent a route.
- Never lorem ipsum in anything handed over. Placeholder text hides whether the layout survives real words.

## 13. Mechanics

- Curly quotes and apostrophes, a real ellipsis character, a real multiplication sign in dimensions.
- A non-breaking space between a number and its unit and inside short pairs that should not split.
- A full stop on every standalone sentence; none on labels, buttons or list fragments.
- Numerals for numbers in interfaces ("3 files"), including under ten.
- Abbreviations only when the audience uses them; no "e.g." and "i.e." in UI text.
- One exclamation mark per product, if any.
- The current year in the footer.

## 14. Checks

- Read only the headings and the first screen. Do they say what this is, for whom, and what to do?
- Swap in a competitor's name. Does any headline still work?
- Is there any number, quote, name or logo that was not supplied?
- Does every button say what it does, and keep its name through the flow?
- Does every error say what happened and what to do?
- Does every empty state say what belongs there and offer the action?
- Is one word used for one concept everywhere?
- Search the text for the patterns in section 11.
- Read it aloud. Anything you would not say to a customer's face, rewrite.
