# Evaluating and iterating a skill

Read this before running an evaluation, when deciding whether a revision is really better, or when grading outputs.

Two separate questions are easy to mix up. Content quality: once the skill has been read, is the result better than without it? Triggering: does the description get the skill opened at the right time? This file covers content quality. Test it by handing the skill to the run explicitly, so triggering noise cannot hide the answer. Triggering has its own test in `references/descriptions.md`.

## 1. Test prompts

Start with two or three prompts and grow the set once the skill is roughly right.

- Write what a real user would type: a concrete task with file names, context and informal phrasing. Include input files where the task needs them.
- Cover the main use, one variant, and one awkward case (messy input, a missing detail, an unusual request).
- Make the result capturable. If the outcome can only be seen after clicking through an interface, phrase the prompt so the thing under test is visible in the first state, or plan how it will be captured. An eval whose output nobody can inspect measures nothing.
- Agree the prompts with the user before running them.

Keep them in a file beside the skill so every iteration uses the same set:

```json
{
  "skill_name": "csv-dashboard",
  "evals": [
    {
      "id": 1,
      "name": "sales-by-region",
      "prompt": "here's sales_2025.csv from finance, can you make me something I can open in the browser that shows revenue by region and month",
      "files": ["fixtures/sales_2025.csv"],
      "expected_output": "One self-contained HTML file with a chart per region",
      "assertions": []
    }
  ]
}
```

## 2. Run with and without, at the same time

For each prompt start two independent runs in fresh contexts:

- With the skill: the run is told the path of the skill and to read it before starting.
- Baseline: the same prompt with no skill. When improving an existing skill, the baseline is a snapshot of the old version, copied aside before any edit.

Why this way:

- Fresh contexts, ideally subagents. The session that wrote the skill already knows its contents, so running the task yourself proves little. Without subagents, run the prompts one by one as a sanity check and say plainly that it was not an independent test.
- Launch both arms together, so they finish together and neither is forgotten.
- The baseline must not be able to reach the skill at all. If the skill is installed where the baseline run can discover it, the comparison is contaminated.
- Give each run a clean working copy of any input, so one run's edits do not leak into another.
- Tell each run where to save its outputs and what counts as the deliverable.
- Record tokens and duration for each run the moment it finishes. That information is usually reported once and not stored.
- Allow generous time: runs that read reference files first regularly take several minutes.

A layout that keeps iterations comparable:

```text
my-skill-workspace/
  skill-snapshot/               the old version, when improving
  iteration-1/
    sales-by-region/
      with_skill/outputs/       plus timing.json, grading.json
      without_skill/outputs/
  iteration-2/
```

## 3. Assertions

While the runs are in progress, write the checks.

- An assertion is objectively verifiable and named so that a reader understands what it checks: "the HTML file opens with no console errors", "the chart has one series per region".
- It must be discriminating: it passes when the task was done properly and fails when it was not. "An output file exists" passes for a wrong file too.
- Check substance: the right content in the file, not only the right file name.
- Where a check can be code (a file parses, a build succeeds, a count matches), write a small script and run it. Scripts are faster and repeatable across iterations.
- Do not force assertions onto taste. Writing quality and visual design are judged by a person looking at the outputs side by side.

## 4. Grading

For each assertion give a verdict and the evidence:

```json
{"text": "The chart has one series per region", "passed": false,
 "evidence": "dashboard.html defines a single dataset named 'Revenue'; regions are summed"}
```

- Read the outputs themselves. A transcript that says "created the chart" is a claim, not evidence.
- The burden of proof is on passing. No evidence, superficial compliance, or success by coincidence all count as fail.
- Besides the listed assertions, pick out claims the run made about its own work ("all twelve fields filled") and verify them.
- Grade the eval as well as the output. Flag an assertion that passed but would also pass for a wrong result, an important outcome nothing checks, and an assertion that cannot be verified from what was saved. A pass on a weak assertion is worse than no assertion, because it gives false confidence.

## 5. Compare

Put the two arms side by side for each prompt: pass rate, duration and tokens, each with the difference. With repeated runs, report mean and spread. Then look for what the averages hide:

| Pattern | Meaning |
| --- | --- |
| An assertion passes in both arms every time | It does not measure the skill; replace it |
| An assertion fails in both arms every time | Broken check, or the task is beyond reach |
| Passes with the skill, fails without | The skill adds value here |
| Fails with the skill, passes without | The skill is doing harm here; find the instruction responsible |
| Results swing between runs | Flaky check or ambiguous instruction; rerun before concluding |
| Much more time or tokens with the skill | Check the transcript for steps that add nothing |

Report observations with their numbers. Keep suggestions for the revision step.

Show the user the actual outputs for every prompt before giving your own assessment, and collect their comments per prompt. An empty comment means that output was fine. Their eye catches what assertions miss, and it is their skill.

## 6. Blind comparison, when it matters

To answer "is the new version really better?" without bias: give a fresh reviewer the two outputs labelled A and B, the task prompt, and no information about which version produced which. Have it build a short rubric from the task (content: correct, complete, accurate; structure: organised, formatted, usable), score both, and choose a winner with reasons. Ties should be rare. Only then reveal which was which, and read both transcripts to find what in the winning skill caused the difference. Use this for close calls; ordinary review is enough otherwise.

## 7. Revise from the transcripts

Read the full transcripts, since the output alone hides how the run got there.

- Generalise. The skill will run on many prompts you will never see, and the test set is only a sample. For each complaint, work out the underlying misunderstanding and fix the instruction that caused it. A special case added for one test prompt is overfitting.
- Explain. When a rule was ignored or misapplied, the usual cause is that the skill never said why it matters. Add the reason before adding emphasis.
- Cut. If the transcript shows time spent on something unproductive that the skill asked for, remove that part and see whether the results hold.
- Bundle. If several runs independently wrote the same helper or followed the same multi-step routine, turn it into a script or an explicit procedure.
- When a problem resists direct instruction, change the framing: a different metaphor, a worked example, a different order of steps. Trying is cheap.
- Draft the revision, then reread it as a newcomer would before running anything.

## 8. Iterate

Rerun the whole set, both arms, into a new iteration directory. For a new skill the baseline stays "no skill". For an existing one, use the version the user started with unless they prefer the previous iteration. Put the new outputs next to the previous ones, with the user's earlier comments visible.

Stop when the user is satisfied, when all comments are empty, or when a round brings no meaningful improvement. Then widen the test set once to confirm the result holds beyond the first prompts, and move on to the trigger test.

Keep the test prompts, fixtures and any grading scripts outside the files that ship with the skill, or in a clearly separate directory, so they do not load with it. Keep a one-line note of each rejected change with its scores.
