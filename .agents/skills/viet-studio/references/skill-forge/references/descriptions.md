# Writing and testing a description

Read this when writing a description from scratch, when a skill under-triggers or over-triggers, or before running a trigger test.

## How triggering works

At the start of a session the model is given a list of installed skills: each name with its description, and nothing else. When a request arrives, the model decides from that list alone whether to open a skill. Three consequences:

- Anything about when to use the skill that is not in the description does not exist at decision time.
- The description competes with every other installed skill. It has to be distinctive, and its first sentence has to carry the essentials, because a long list may be shortened.
- The model consults a skill when it expects to need help. A request it can finish in one obvious step ("read this file", "rename this variable") often triggers nothing, whatever the description says. This is correct behaviour and also a trap for testing: trivial test queries tell you nothing.

## Anatomy

A description that works has four parts, in this order:

1. What the skill does, in third person, in terms of the outcome. "Builds single-file HTML dashboards from CSV or JSON data."
2. When to use it, as categories of user intent and situation. "Use whenever the user wants charts, KPIs, a metrics page or a quick view of some data."
3. A push past the literal: "even if they never say dashboard". Models under-use skills more often than they over-use them, so lean slightly toward triggering.
4. The boundary with the nearest neighbour: "Not for slide decks (use page-templates)."

Add the phrases users really type, including other languages they write in. A Vietnamese speaker who types "làm cái bảng thống kê" will not match a description that only knows the word "dashboard".

Constraints:

- Hard limit 1024 characters. Aim for 100 to 200 words at most; under about 700 characters is a good working budget when many skills are installed, since every description is paid for in every session.
- No angle brackets.
- In an unquoted YAML value, `: ` ends the scalar with an error and ` #` starts a comment that silently cuts the rest. Reword, or quote the whole value.
- Do not describe the workflow. If the description lists the steps, the model may act on that summary and never read the body.
- Focus on the user's goal. Implementation details ("uses pypdf", "calls the layout engine") help nobody decide.

## Before and after

```yaml
# Says what, not when
description: Helps with PDF files.

# Lists steps, so the body may be skipped
description: Extracts text from a PDF, then cleans it, then writes Markdown and reports the page count.

# Overfitted list of queries, grows forever
description: Use for "extract text from report.pdf", "get tables from invoice.pdf", "read the Q3 pdf", "pdf to md"...

# Works
description: Reads, fills, splits, merges and converts PDF files. Use whenever a task involves a .pdf, a scanned document or a form to fill, including requests such as "pull the tables out of this report" that never say PDF. Not for creating Word or slide documents.
```

## Fixing under-triggering

Check, in order:

1. Does the description contain the words and file types the user actually used? Compare with real prompts.
2. Is the "when" stated as intent ("wants to", "is trying to", "mentions") and not as a restatement of the name?
3. Is the key cue in the first sentence?
4. Is there a neighbouring skill whose description claims the same ground more strongly? If so, sharpen both boundaries.
5. Was the prompt trivial? Then no skill was needed, and nothing is wrong.

Widen by adding a category of intent, never by appending the failed query word for word.

## Fixing over-triggering

1. Find the shared keyword that pulled the skill in.
2. Add or sharpen the "not for" clause, naming the skill that should handle the near-miss.
3. Replace a broad noun ("documents", "data", "code") with the specific thing.
4. If two skills cannot be told apart in a sentence, merge them and split the variants into reference files.

In a family of complementary skills, two skills triggering on one prompt can be correct (a UI build may need both the design skill and the motion skill). Count it as a failure only when the second skill has no business there.

## Trigger test

Do this last, after the body is settled, since rewriting the body can change what the skill is for.

### 1. Write about 20 queries

Eight to ten that should trigger, eight to ten that should not. Save them as JSON so the test can be rerun:

```json
[
  {"query": "there's a file exports/don-hang-thang-10.csv from the shop backend, about 4k rows. can u make a page i can send my partner showing orders per day and the top 10 products", "should_trigger": true},
  {"query": "the orders csv has two date formats mixed in the created_at column, clean that up and save it back", "should_trigger": false}
]
```

Make every query realistic: concrete, with file names, a bit of backstory, column names, casual wording, the odd typo or abbreviation, and a mix of lengths. "Format this data" is too bare to test anything.

Should-trigger queries cover different phrasings of the same intent, formal and casual; cases where the user never names the skill or the file type; uncommon uses; and cases where this skill competes with another and should win.

Should-not-trigger queries are near-misses: they share keywords or a domain with the skill and need something else. An obviously unrelated query (a sorting algorithm question put to a dashboard skill) passes trivially and tests nothing. For each negative, note which skill or plain behaviour should handle it.

A minimum for any skill worth keeping: three positive queries, two near-miss negatives, and one behavioural test of the output.

Show the set to the user and let them correct it. Bad queries produce a bad description.

### 2. Run each query in a fresh session

The skill must be installed where the model can discover it (a personal or project skills directory), because this test is about discovery. Reading the file by path tests the body, which is a different question.

- By hand: start a new session, paste the query, and note whether the skill was invoked before any other work began.
- Scripted: run the command-line client once per query in non-interactive mode with streamed JSON output, from an empty scratch directory, and look for a skill invocation carrying this skill's name in the event stream. Check the flags against the installed client's help before relying on them. Use the same model the user normally runs.

Practical points:

- Run each query three times and record the rate, since triggering is not deterministic. Count a should-trigger query as passing at two of three or better, and a should-not-trigger query as passing at zero or one of three.
- Use an empty working directory. A should-trigger prompt may start writing files, and they should land somewhere disposable.
- Allow at least 300 seconds per query. Some runs begin working before they reach for the skill.
- If another copy of the same skill is installed (a published version alongside the local edit), disable it for the test. The run cannot tell the copies apart, and you would be scoring the wrong description.

### 3. Improve without overfitting

- Split the queries: about 60% to tune against, 40% held out. Choose the final description by its held-out score, so a description that memorised the tuning set does not win.
- From the failures, infer the category of intent that was missed or wrongly claimed, and edit for that category.
- Try structurally different wordings between rounds, not small edits of the same sentence. Five rounds is usually enough; if the score has not moved by then, the problem is the skill's scope and not its wording.
- Keep the length in check each round. Accuracy bought with 300 extra characters is paid for in every session.

### 4. Record

Show the user the old and new description with both scores. Keep the query file next to the skill's other test material so the test can be repeated after later edits. If a change was tried and rejected, note it in one line with its before and after score, so nobody retries it.
