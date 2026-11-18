---
name: my-skill
description: TODO one sentence in third person on what this skill does and for which inputs. Use when the user asks for that outcome, names its usual files or phrases, or describes the problem without naming it. Not for the neighbouring task that another skill owns.
---

# Skill title in sentence case

Two or three sentences. What a good result looks like here, and the usual way this task goes wrong when done without the skill. No "when to use" section: that belongs in the description, because the body is only read after the skill has triggered.

## Workflow

1. First action, in the imperative, with the reason in a clause when it is not obvious.
2. Second action. Name the real command, file or value. "Run the test command and read the failures" beats "make sure it works".
3. A decision point, stated as a rule: if the input is A, do X; otherwise do Y.
4. Verification that produces evidence: a command to run and what its output should show, a screenshot, a measured number.

## Rules that are easy to get wrong

- A rule the model would not follow by default, with why it matters.
- A threshold or value: the number, its unit, and where it applies.
- An anti-pattern by name, with what to do instead.

## Example

Input: a realistic request, in the words a user would type.

Output: what a good result looks like, short enough to read in ten seconds.

## Output format

State the shape of the deliverable only when it must be the same every time. Otherwise delete this section.

## Going deeper

Delete this section if the skill has no bundled files. Otherwise list each one with the condition for opening it, for example "read the file for provider X only when the project uses provider X" or "run the checker script on the output before reporting". Write real paths here once the files exist; the validator checks them.

## Done when

- An observable condition, with the evidence that shows it.
- Another one. Three to six in total.
