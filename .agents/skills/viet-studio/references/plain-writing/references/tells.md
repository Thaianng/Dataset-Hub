# Machine-writing tells: the full catalogue

Read this when revising anything longer than a few paragraphs, or when a text feels generated and the short table in guide.md does not explain why.

## Contents

- Why the patterns exist
- How to weigh a tell
- A. Staging instead of stating
- B. Rhythm applied by rule
- C. Inflation and borrowed authority
- D. Formatting applied by rule
- E. Leftovers from the chat and the draft
- F. Writing for the wrong reader
- G. The second generation: tells that look like good writing
- What is not a tell

## Why the patterns exist

A language model picks the continuation that fits the widest range of subjects and readers. A person writing for one reader about one subject makes uneven, specific choices. Every pattern below is a version of the widest-fit choice: a sentence that signals importance where a fact should be, a shape applied whether or not the meaning has that shape, or context supplied for a reader who already has it.

Word lists age quickly, since each model generation drops the words that were mocked in the last one. The structural habits persist, so learn the shapes and treat the word lists as examples.

## How to weigh a tell

- Act on sight: the patterns in section A, chat leftovers in section E, and invented specifics in section G. A careful writer rarely makes these on purpose.
- Weak alone: dashes, hedges, passive voice, hyphenated pairs, curly quotes, a single stock word. Act when several appear in one passage.
- A tell is stronger the more often it repeats. One contrast frame in an essay is a choice; five are a tic.
- Text written before late 2022 is not model output, whatever it looks like.

## A. Staging instead of stating

### A1. Not X but Y

Forms: "not X but Y"; "not just / only / merely X, but Y"; "it isn't X, it's Y"; "X rather than Y"; the contrast split over two sentences ("This doesn't mean X. It means Y."); a clipped negative tail (", no setup required").

The negative half names something nobody claimed. Keep a contrast when the reader really holds the belief being corrected, or when both halves carry information.

> Before: Logging isn't about collecting data. It's about telling the story of your system.
> After: Log the request ID on every line so one request can be followed across services.

> Before: This does not mean the old API is going away. It means new features land in v2 first.
> After: The old API stays. New features land in v2 first.

> Before: Themes come from a single file, no hunting through components.
> After: Themes come from a single file, so there is one place to change a colour.

### A2. One-line closers and dramatic fragments

Forms: a one-sentence paragraph restating the paragraph above; "That's the real win."; "Read that again."; a sentence after an example that names what it showed ("This shows why testing matters."); rows of fragments ("No config. No build step. No surprises."); a word in capitals or with full stops between words.

Cut a closer that repeats. Keep a short sentence when it adds a new fact or consequence. Merge fragments into one sentence with a claim in it.

> Before: We deleted the retry wrapper. No fallback. No safety net. Just the raw call. It was terrifying.
> After: We deleted the retry wrapper and called the API directly. Failed calls rose from 0.2% to 0.3%, which we decided to accept.

### A3. Sayings that sound deep

Forms: "the real question is", "at its core", "fundamentally", "what really matters", "X is the Y of Z", "the language of", "the currency of", "X becomes a trap".

An ordinary point dressed as a hidden truth. Replace it with the specific claim.

> Before: At its core, documentation is the currency of trust between teams.
> After: Teams stop asking us questions in chat once the endpoint docs include a working example.

### A4. Staged run-up

Forms: "Let's dive in", "Let's break this down", "Here's what you need to know", "Without further ado", "Quick note:", "Honestly?", "Look,", "Here's the thing", "Real talk", and a question answered at once ("The result? Three hours saved.") or a colon reveal ("One thing changed: everything.").

Remove the run-up entirely. "Honestly" inside a casual sentence is ordinary speech; the tell is the standalone opener before a routine claim.

> Before: So is it worth migrating? Honestly? It depends on your test suite.
> After: Whether to migrate depends on your test suite: with fewer than 200 tests it takes an afternoon.

### A5. Arguing with no one

Forms: "This isn't about", "I'm not saying", "To be clear", "Don't get me wrong", "Some might say", "A tempting approach would be", "You might think".

The text answers an objection or rejects an option that appears nowhere else. Remove it and state the claim. Keep an option the reader would really weigh, and an objection that is attributed to someone.

> Before: A tempting approach would be to store the token in localStorage, but that exposes it to scripts. We use an HttpOnly cookie.
> After: The token lives in an HttpOnly cookie, so page scripts cannot read it.

(Keep the first version in a design document whose reader was about to choose localStorage.)

## B. Rhythm applied by rule

### B1. Forced triads

Three adjectives, three nouns, three parallel examples, or three short facts followed by a lesson, when the meaning has one or two parts. Check that each item is a distinct idea. Develop the strongest one or list the real number.

> Before: The workshop offers hands-on labs, expert guidance, and lasting connections.
> After: The workshop is four labs over two days, each run by the engineer who built the system.

### B2. Repeated sentence openings

Several sentences in a row starting with the same subject ("It supports... It provides... It enables..."). Merge, change the subject, or lead with the action. Deliberate repetition for effect is fine once.

> Before: The CLI reads the config. The CLI validates it. The CLI then starts the server.
> After: The CLI reads and validates the config, then starts the server.

### B3. Dashes as the universal connector

Em dashes, spaced en dashes and double hyphens joining clauses. Each one skips the decision about how the clauses relate. Replace with a period (separate thoughts), a comma (aside), a colon (the second part explains the first), or parentheses (skippable). Leave hyphens and dashes in code, commands, paths, URLs and number ranges. Weak alone; a writer's sample that uses dashes sets the rate.

> Before: The migration — which touches every table — runs in one transaction -- so a failure leaves nothing half-done.
> After: The migration touches every table and runs in one transaction, so a failure leaves nothing half done.

### B4. Stacked qualifiers

"could potentially", "might arguably", "in some cases it may", "it's possible that perhaps". Usually added to repair an overstatement. Keep one hedge where the doubt is real and say what is unknown. Keep scope statements, legal and safety notices, and measured uncertainty. Weak alone.

> Before: It may be possible that the leak could be related to the image cache in certain situations.
> After: The leak is probably in the image cache: memory grows only on pages with galleries. We have not confirmed it with a heap snapshot.

### B5. Hyphenated pairs in every position

Compound modifiers keep the hyphen before a noun ("a well-documented API") and lose it after ("the API is well documented"). Hyphens everywhere are a weak signal.

### B6. Passive voice hiding the actor

"The data is processed and the results are stored." Name who acts when that helps the reader. Passive is right when the actor is unknown or irrelevant. Weak alone.

> Before: No configuration is needed. Backups are handled automatically.
> After: You do not need to configure anything. The server backs up the database every night at 02:00.

### B7. Perfect evenness

Every paragraph the same length, every list item the same shape, every section the same arc of claim, three points and closer. Spend words where there is most to say; let one section be two lines.

## C. Inflation and borrowed authority

The fact underneath is usually sound. Keep it and remove the dressing.

### C1. Inflated significance

"marks a pivotal moment", "plays a key role", "stands as a testament", "reflects a broader shift", "setting the stage for", "lasting legacy", stock sections such as "Challenges and future outlook", and closing paragraphs about a bright future.

> Before: The switch to TypeScript represents a significant milestone in the team's journey toward code quality.
> After: The team finished moving the codebase to TypeScript in March. Type errors now fail the build.

> Before: Despite these challenges, the project continues to thrive and the future looks bright.
> After: (cut; end on the last concrete fact)

### C2. Stock vocabulary

Words models use far more than people do: additionally, align with, crucial, delve, enhance, foster, garner, highlight (verb), interplay, intricate, key (adjective), landscape, leverage, meticulous, pivotal, realm, robust, seamless, showcase, tapestry, testament, underscore, valuable, vibrant; and in product copy: elevate, unlock, unleash, empower, harness, supercharge, effortless, cutting-edge, revolutionary, holistic, world-class, game-changing, next-generation, reimagine.

Each stands in for a fact: "seamless" for the actual setup steps, "robust" for the failure it survives, "powerful" for the figure. A word used literally for the domain stays (robust statistics, a climbing harness, a key in a map).

> Before: The library provides a robust and seamless way to leverage caching.
> After: The library caches responses on disk and survives a restart.

### C3. Avoiding "is" and "has"

"serves as", "stands as", "functions as", "represents", "boasts", "features", "offers". Use the plain verb.

> Before: The dashboard serves as the central hub and boasts over 40 widgets.
> After: The dashboard is the home screen and has 43 widgets.

### C4. The -ing rider

A participle phrase bolted onto a fact to make it sound deeper: ", ensuring a smooth experience", ", highlighting the importance of", ", reflecting our commitment to". Keep the fact; keep the rider only if it states a consequence that is true and specific.

> Before: Requests are queued, ensuring reliability and enhancing the user experience.
> After: Requests are queued, so a burst of uploads no longer returns 503.

### C5. Sales register

"powerful", "stunning", "breathtaking", "world-class", "nestled in the heart of", "rich heritage", "diverse array", "must-have", "takes X to the next level". State what the thing is.

> Before: Nestled in the heart of the old quarter, this stunning cafe offers a rich coffee experience.
> After: A twelve-seat cafe on Hang Bac street, roasting its own beans since 2015.

### C6. Vague attribution

"experts say", "studies show", "many users report", "industry observers note", "widely regarded as", a list of prestige outlets with no quotation. Name the source and what it said. If there is none, cut the claim. A missing citation by itself is not a tell; most writing is unsourced.

> Before: Research shows that code review significantly reduces defects.
> After: In our last two quarters, 31 of 44 production bugs came from changes merged without review.

### C7. Vague association

"associated with", "linked to", "connected to", "in connection with". Say what the relationship is. If it is unknown, keep the vague wording and do not invent one.

> Before: She has been associated with the project since 2019.
> After: She has maintained the parser since 2019.

## D. Formatting applied by rule

### D1. Bold-label bullets

A vertical list where each item opens with a bold label and a colon, and the sentence after it repeats the label. Turn it into prose, or into a plain list without labels. Keep labels that are real field names or options the reader will look up.

> Before:
> - **Speed:** The app is now faster thanks to speed improvements.
> - **Reliability:** Reliability has been enhanced across the board.
>
> After: Startup takes 1.2 s, down from 3 s, and the sync job retries three times before giving up.

### D2. Decorative headings

Title Case On Every Word; emoji or arrows in headings and list items; a horizontal rule between every section; a top heading repeating the title; a heading written for effect ("The numbers, at a glance") where a name would do ("Benchmark results"). Use sentence case and name the contents.

### D3. Bold scattered through paragraphs

Terms bolded for no reason the reader can use. Bold is for the one thing that must not be missed.

### D4. Curly quotes in plain-text contexts

Curly quotes in a commit message, a config file or a code comment. Most editors curl automatically, so this is weak alone. Match the target format.

## E. Leftovers from the chat and the draft

### E1. Chat residue

"Great question!", "Certainly!", "Here is the revised version:", "I hope this helps", "Let me know if you'd like me to expand", "Would you like me to...". Remove the wrapper, keep the content.

### E2. Knowledge disclaimers and gap-filling guesses

"As of my last update", "while specific details are limited", "based on available information", followed by a plausible guess ("it was likely founded in the 1990s"). State what the source does not say, or cut the sentence.

> Before: While details of the original design are not well documented, it likely used a relational database.
> After: The design notes do not say which database the first version used.

### E3. Heading restated in the first sentence

"## Performance" followed by "Performance matters." Delete the restatement and start with content.

### E4. Writing about the document

"This document provides an overview of", "The following section outlines", "This was rewritten to replace the old approach", "compiled from several sources". Describe the subject. Keep a source the reader can follow and a caveat that changes what the reader should do.

> Before: This function was added to replace the previous loop-based implementation, which was slow.
> After: Looks up users by ID in a map, O(1) per call.

### E5. Placeholders and template tokens

"[Company Name]", "lorem ipsum", "TODO: add details", "{{name}}", raw Markdown asterisks on a rendered page. Write the real words or remove the element.

## F. Writing for the wrong reader

### F1. Re-explaining what the reader knows

A short reply that restates the problem, walks through the diagnosis and lays out the evidence before reaching the decision in the last line. Each sentence reads fine on its own, so sentence-level cleanup misses it. Lead with the decision and keep the one fact that could change the reader's mind. The diagnosis goes in the ticket.

> Before: You're right that the flaky test is caused by the shared fixture. I looked into it and the fixture is created once per module, so when two tests modify it the second one sees stale state. I verified this by running them in isolation, where both pass. We could fix it by making the fixture function-scoped, though that adds about 40 seconds. So I think we should do that.
> After: Agreed. I'll make the fixture function-scoped. It adds about 40 seconds to the suite, which seems worth it to stop the flakes.

### F2. Explaining too little to a cold reader

The opposite failure: internal names, ticket numbers and abbreviations in a document for outsiders. Define a term on first use or replace it with a description.

## G. The second generation: tells that look like good writing

These survive review because each resembles competent copy.

- One house voice for every subject: warm, wry, modest, slightly literary. A payroll tool and a bakery sound alike. Fix by choosing a register for this author and this reader.
- Invented specifics: a time of day, a batch number, a percentage nobody measured, used as decoration because detail persuades. Act on sight. Only facts from the source.
- Two-fragment headings: "Six rooms. One courtyard." Fine once per document.
- Number-pair headings: "Three clients, three kinds of trouble."
- Negation runs: "No contract. No setup fee. No catch." Keep one only when each item is a refusal the reader can check.
- Virtue words about oneself: honest, calm, quiet, simple, thoughtful, genuinely, carefully. Show it with a fact or an admitted limit.
- The dry closing line on most paragraphs, and a sign-off quip in the footer.
- The default cast: the same few plausible names for people and companies in every example. Use names the source gives, or names that fit the place and period.
- A row of three or four round statistics with one-word labels.
- Polished testimonials, always three, each a tiny story with a number.
- Process talk: "Below, you'll find", "Here are three reasons".

## What is not a tell

Correct grammar and spelling. Plain "is" and "has". "In order to". One transition word. One hedge. A list of three when there are three things. Title case when it is the house style. A refrain used on purpose. A formal word outside the lists above. Salutations and sign-offs on letters. Persuasion on a sales page that rests on checkable facts. Text the author wrote and wants kept.
