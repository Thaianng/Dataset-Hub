# Structure by document type

Read the section for the document being written. Each gives the reader, the first line, a skeleton, a length, and the way it usually goes wrong. If the project already has a convention (an existing README layout, a PR template, a commit style), match it and use these only to fill gaps.

For an architecture decision record, a changelog or release notes, use `ship-safely`. For a spec, proposal or design doc that needs an interview and section-by-section drafting, use `shape-idea`, then come back here for the prose pass.

## README

Reader: someone who found the project and has two minutes to decide whether to use it, or a teammate who needs to run it.

First line: what the project is, in one sentence with the category noun ("A static site generator for illustrated history books").

Skeleton:

```markdown
# Name

One or two sentences: what it is, who it is for.

## Quick start

    git clone ...
    npm install
    npm run dev     # http://localhost:5173

## Commands

| Command | What it does |
| --- | --- |
| `npm run build` | Writes the site to `dist/` |
| `npm test` | Runs unit tests |

## How it is organised

Three to eight lines on the main directories and the one design decision a newcomer must know.

## Contributing / License
```

Rules: the quick start must work when pasted into a clean checkout, so run it before shipping. Show expected output for any step that can fail silently. Put requirements (Node version, env vars) before the commands that need them. Leave out badges, a vision statement, and feature lists made of adjectives.

Goes wrong when: it opens with a slogan, the install steps were never run, or it documents the code structure and never says how to start the thing.

## PR description

Reader: a reviewer who knows the codebase and has not seen this change.

First line: what the change does and why, in terms of behaviour.

Skeleton:

```markdown
Fix duplicate rows when the create button is clicked twice.

The handler had no in-flight guard, so a double click sent two POSTs.
This disables the button while the request is pending and makes the
endpoint idempotent on the client-generated ID.

Testing: new unit test for the guard; reproduced the double click by
hand in Chrome and Firefox, one row each time.

Review notes: the idempotency check adds one indexed lookup per create.
Not in this PR: the same pattern in the edit form (#412).
```

Rules: describe the final state, and leave out the story of how the work went. Say how it was tested with enough detail to repeat. Point at the part that deserves the reviewer's attention. State what was left out on purpose. Screenshots for visible changes. Length follows risk: two lines for a typo, a screen for a migration.

Goes wrong when: it lists files changed (the diff shows that), uses a bold-label bullet for every commit, or ends with "This PR improves robustness and maintainability."

## Commit message

Reader: someone running `git log` or `git blame` a year from now.

Shape: a subject line in the imperative, about 50 characters and at most 72, no full stop. A blank line. A body that says why the change was needed and anything surprising about how, wrapped at 72. Follow the repository's prefix convention if it has one.

```text
Guard create button against double submit

A second click before the response arrived sent a duplicate POST.
Disable the button while pending; server dedupes on client ID.
```

Goes wrong when: the subject says "Update files" or "Fix bug", or the body narrates the debugging session.

## Code comment and docstring

Reader: the next person to change this line.

Write the reason, the constraint, or the trap. Never restate what the code says, describe the previous implementation, or leave a TODO for something that could be done now.

```js
// The window opens on the first request after the previous one expires,
// not on a clock boundary, so a client can spend the limit twice in a row.
```

A docstring for a public function gives what it returns, what it throws and under which condition, and one example call.

## Announcement or launch note

Reader: users or colleagues skimming a channel. Most read only the first sentence.

First line: what changed and from when. "Offline mode ships today in version 3.0, on every plan."

Skeleton: the change and the date; who is affected; what it lets them do, with one concrete example; anything they must do, with a deadline; where to ask questions. One link to details.

Rules: no exclamation marks doing the work of news. No "we're thrilled". No history of the project before the news. If something breaks or is removed, say so in the second sentence, never at the bottom.

Goes wrong when: the news is in paragraph three, or the text reads as true of any feature from any company (run the swap test).

## Status update

Reader: a lead or neighbouring team with some context, reading in 30 to 60 seconds.

Shape: three short parts, each one to three sentences, each with a number where one exists.

```text
Search team, 10-14 Nov
Progress: Shipped typo tolerance to 100% of users; zero-result searches fell from 8.1% to 5.4%.
Plans: Start the synonym dictionary; first 200 entries by Friday.
Problems: Index rebuild takes 6 hours and blocks deploys. Need a decision on the second cluster by Wednesday.
```

Scale the grain to the audience: a team reports features and bugs, a department reports milestones and hires. A problem states what is needed and from whom.

Goes wrong when: progress is a list of activities ("worked on", "continued") with no result, or a blocker is softened until nobody realises a decision is being asked for.

## Message to a colleague

Reader: one busy person, possibly on a phone.

First line: the ask or the answer, with the deadline. Then only what they need to act: one or two facts, one link. If the message needs more than five or six lines, it is a document; write that and send the link with a one-line summary.

```text
Can you review #418 before Thursday's release cut? It changes the
login rate limit (20 lines). The risky part is the Redis key format.
```

When replying in a thread, do not rebuild the context the other person wrote. Answer, give the one reason that might change their mind, stop.

When asking for help, include what was tried and the exact error, so the first reply can be an answer and not a question.

Goes wrong when: it opens with pleasantries and background and puts the ask last, or says "quick question" before a long one.

## Incident or outage note

Reader: affected users or stakeholders, anxious and wanting to know what to do.

Shape during the incident: what is broken and for whom; what works; what to do meanwhile; when the next update comes. State a cause only once it is confirmed. Give times with a time zone.

```text
Since 09:40 ICT, uploads over 10 MB fail with a timeout. Smaller uploads
and everything else work. We have found the cause and are deploying a fix.
Next update at 10:30 ICT.
```

Afterwards: what happened, impact in numbers, cause, fix, and what changes to prevent a repeat. Plain and without self-blame or reassurance filler.

## FAQ answer

Reader: someone with exactly that question.

Shape: the question in the words people actually use, one sentence. The answer in one or two sentences, starting with yes, no, or the fact. A link to the authoritative source. Say plainly when something is undecided and who will decide.

Goes wrong when: the answer restates the question, or a hard question gets a paragraph of context and no answer.

## Digest or newsletter

Reader: a whole organisation, skimming.

Shape: grouped sections of short items, each item one or two sentences with a link, written as "we". Lead each group with the item that affects the most people. Leave out anything relevant to one team only.

## How-to guide

Reader: someone with a task to finish.

Shape: the goal in one line; prerequisites; numbered steps, one action each, with the command and the expected output; a final step that verifies the result; a short list of the errors people actually hit, each with its fix.

Keep explanation out of the steps. If background is needed, link to a separate explanation page. Reference pages (every option, every field) are a third kind of document: complete, uniform and dry, organised for lookup.

Goes wrong when: steps hide two actions in one, the expected output is missing so the reader cannot tell whether it worked, or the commands were not run against the current version.

## Checking any document against its code

Documentation is only good if it is still true. Before polishing the prose of a page that describes code, run the commands it shows and confirm the paths and flags exist. When the last change to the code is newer than the last change to the page, treat the page as suspect until checked:

```bash
git log -1 --format='%h %ad' --date=short -- src/rate-limiter.js
git log -1 --format='%h %ad' --date=short -- docs/rate-limiter.md
```

If history cannot answer (a shallow clone, a rebase), say "cannot tell" in the report; do not call the page current.
