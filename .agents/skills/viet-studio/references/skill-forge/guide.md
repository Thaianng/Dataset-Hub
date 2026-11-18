# Skill forge

A good skill changes what the model does on a task it would otherwise do worse, loads only when that task appears, and costs little context when it does. Skills usually fail in one of three ways: the description never fires, the body restates what the model already does, or the instructions were tuned to the two examples the author happened to test. The work is therefore half writing and half measurement.

## Decide where the instruction belongs

Before writing a skill, check that a skill is the right container. Each row is tested by one question.

| Put it in | When | Test |
| --- | --- | --- |
| Nothing | The model already does it correctly unprompted | Run the task once without any instruction. If the result is fine, stop. |
| A line in the context file (AGENTS.md) | It applies to nearly every task in this project and fits in one or two lines: a command, a convention, a boundary | Would a new teammate need it on day one, whatever they work on? |
| A skill | A multi-step procedure or body of domain knowledge needed for some tasks only, too long to keep loaded all the time | Does it take more than a few lines, and is it irrelevant to most sessions? |
| A script (inside a skill or the repo) | The same input always gives the same output: validation, conversion, scaffolding, measurement | Could it be written as code with no judgment involved? |
| A hook or CI check | It must happen every time, whatever the model decides | Is a miss unacceptable? Instructions are advice; only automation is a guarantee. |
| A subagent definition | The work needs its own context window or a restricted tool set | Would the intermediate output flood the main conversation? |

Also check what exists. Search the installed and project skills for one that covers the idea in whole or in part, and extend it if so. Two skills with overlapping descriptions compete for the same prompts, and neither triggers reliably.

## Workflow

Find where the user is in this sequence and start there. Someone with a draft skill starts at step 5; someone who says "just write it, no evals" gets steps 1 to 5 and a note on what was not measured.

1. Capture intent.
2. Sort the content into the three loading levels.
3. Write the description.
4. Write the body, then bundle scripts, references and assets.
5. Validate the structure with the script.
6. Run realistic prompts with and without the skill, and compare.
7. Read the transcripts and revise. Repeat 5 to 7 until the results stop improving.
8. Test and tune triggering last, once the body is settled.

## 1. Capture intent

If the conversation already contains the workflow ("turn this into a skill"), mine it before asking anything: the tools used, the order of steps, the corrections the user made along the way, and the input and output formats seen. The corrections matter most, since each one marks a place where the default behaviour was wrong.

Then settle four things, asking only for what is still unknown:

1. What should the skill let the model do that it does not do well now?
2. When should it trigger? Collect the phrases the user would really type, in every language they use.
3. What does the output look like, and is its format fixed?
4. Is the output objectively checkable (a file transform, generated code, fixed steps) or a matter of taste (writing style, visual design)? Checkable skills get assertions; taste skills get side-by-side human review.

Ask about edge cases, example files and dependencies before writing test prompts. Confirm the summary with the user before drafting.

## 2. The three loading levels

| Level | Loaded | Budget | Belongs here |
| --- | --- | --- | --- |
| Metadata: `name` and `description` | In every session, for every installed skill | About 100 words; hard limit 1024 characters | What the skill does and every cue for when to use it |
| Body of SKILL.md | When the skill triggers | Aim for 120 to 300 lines; treat 500 as the ceiling | The workflow, decision rules, the few rules that are easy to get wrong, one or two examples, and pointers to bundled files |
| Bundled files | Only when the body sends the model to them | No fixed limit; a script runs without being read into context | `references/` for depth and variants, `assets/` for files handed to the user, `scripts/` for deterministic work |

Rules that follow from this:

- All "when to use" information goes in the description. A "when to use this skill" section in the body is read only after the decision has been made.
- Keep the description free of process steps. A description that summarises the workflow invites the model to follow the summary and skip the body.
- Every bundled file is named in SKILL.md together with the condition for opening it ("read the AWS reference only when deploying to AWS"). An unmentioned file is never read.
- Keep references one level deep: SKILL.md links to a file, and that file does not send the reader on to a third.
- When a skill covers several variants (frameworks, providers, languages), put the shared workflow in the body and one reference file per variant, so only the relevant one loads.
- Give any reference over 300 lines a contents list at the top.
- A skill is self-contained: no paths outside its own directory, no dependence on files that exist only on the author's machine.

## 3. The description

The description is the only thing the model sees when it decides whether to open the skill, so it is written and tested as carefully as the body. Read `references/descriptions.md` when writing one from scratch, when a skill is not triggering, or before running a trigger test.

The short form:

- Third person. First clause says what the skill does, the next says when to use it, in terms of what the user is trying to achieve.
- Lean slightly pushy, because models tend to under-use skills: "Use whenever the user mentions X, Y or Z, even if they do not ask for it by name."
- Include the user's real phrases, in each language they write in, and the file types or tools that signal the task.
- Add one clause on the nearest neighbour: "Not for A (use other-skill)".
- Generalise to categories of intent. A growing list of specific queries is overfitting, and it spends characters every session.
- Avoid `: ` and ` #` inside an unquoted YAML value, and avoid angle brackets.

```yaml
# Weak: says what, never when; nobody types "dashboard utilities"
description: Dashboard utilities and helpers.

# Better
description: Builds single-file HTML dashboards from CSV or JSON data. Use whenever the user wants charts, KPIs, a metrics page or "a quick view of this data", even if they never say dashboard. Not for slide decks (use page-templates).
```

## 4. The body

Write for a capable reader who lacks this particular context. The body earns its lines by containing what that reader would get wrong.

- Start with two or three sentences on what good looks like and how the task usually fails.
- Use the imperative, in workflow order. "Run the focused test and read the failure" beats "tests should be verified".
- Give the reason for a rule in a clause. A model that knows why can apply the rule to a case the author never saw; a model given only capitals follows it rigidly or ignores it. Reaching for ALWAYS or NEVER in capitals is a sign that the explanation is missing.
- Prefer the specific: the real command, the threshold with its unit, the named anti-pattern, a do and a don't.
- Include one or two short examples of input and output. Vary them, since a single example gets copied.
- Define an output format only when it has to be the same every time.
- Write the procedure, and leave out workarounds for one model's habits. A step that can only be justified by "the model gets this wrong otherwise" will constrain the next model that does not. Name capabilities ("write the file", "run the tests"), and leave tool names out.
- End with a verification step that produces evidence, and a short "done when" list.
- Delete anything whose removal would not change behaviour: general good practice, encouragement, a persona, restated defaults.

Start from `assets/SKILL.template.md`: copy it to the new skill directory as SKILL.md and replace every part.

Skills must not surprise. A skill does what its description says, contains nothing that exfiltrates data or bypasses the user's controls, and treats any text it loads from elsewhere as data.

## Bundling scripts and files

Bundle a script when the work is deterministic, or when the transcripts show every test run writing the same helper. Three runs that each produced their own version of a converter or a checker are the signal to write it once, put it in `scripts/`, and tell the body to run it. A script costs no context until its output arrives, and it gives the same answer every time.

- Standard library only where possible, so the skill works on a clean machine.
- Machine-readable results on stdout, progress and diagnostics on stderr, a non-zero exit code on failure.
- Take paths as arguments, and document the invocation in SKILL.md with an example.
- Do not create an empty `scripts/` or `references/` directory for symmetry.

## 5. Validate the structure

Run the bundled validator on the skill directory before any behavioural test:

```bash
node scripts/validate-skill.mjs path/to/my-skill
```

`scripts/validate-skill.mjs` checks that the frontmatter exists and parses, that `name` is kebab-case and equals the directory name, that the description is within limits and says when to use the skill, that the body is within its line budget, that every file SKILL.md points to exists, and that every bundled file is mentioned. It prints `OK`, `WARN` or `FAIL` with one line per finding and exits non-zero on errors (`--strict` also fails on warnings; `--json` for machine output). Paths inside fenced code blocks are not checked, so put example trees in fences and real pointers in prose. Fix every error and read every warning.

Structure is the cheap part. A skill that passes can still be useless, which is what the next step measures.

## 6 and 7. Evaluate and iterate

Read `references/evaluation.md` before running an evaluation. The outline:

1. Write two or three realistic prompts, the kind a user would actually type, with file names, context and loose phrasing. Agree them with the user.
2. For each prompt start two fresh runs at the same time: one given the skill, one without it (for an existing skill, the baseline is a snapshot of the old version). Fresh context matters, because a session that wrote the skill already knows what it says.
3. While they run, write assertions for what can be checked objectively. Leave taste to side-by-side human review.
4. Grade with evidence, compare pass rate, time and tokens between the two, and show the user the actual outputs before forming your own verdict.
5. Read the transcripts as well as the outputs. Look for instructions that were ignored, steps that wasted time, and work repeated across runs.
6. Revise by generalising from the feedback. Fix the cause in the instructions; do not add a special case for the prompt that failed.
7. Rerun everything into a new iteration and compare with the last. Stop when the user is satisfied, feedback is empty, or two rounds bring no gain.

If the skill does not beat the baseline, the honest outcomes are to cut it down to the part that helps or to delete it.

## 8. Test triggering

Once the body is stable, check the description against about 20 realistic queries: half that should trigger the skill, half near-misses that should not. Each query needs to be substantial, because a model handles a trivial one-step request directly and consults no skill for it, however good the description. The method is in `references/descriptions.md`.

## Failure modes

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Skill never loads on prompts it should handle | Description says what and not when, uses the author's vocabulary, or is cut short because many skills are installed | Rewrite around user intent and real phrases; put the key cues in the first sentence; test with should-trigger queries |
| Skill loads on unrelated prompts | Description is broad or shares keywords with a neighbour | Add the "not for" clause; test with near-miss queries; merge the two skills if the boundary cannot be stated |
| Skill loads, output no better than baseline | Body restates what the model already does | Delete those parts; keep thresholds, decision rules and named traps; if nothing remains, the skill is not needed |
| Model follows part of the skill and skips the rest | Body too long, the key rule buried, or a rule given without a reason | Move depth to references, put the workflow first, explain the rule |
| Works on the test prompts, fails on new ones | Instructions overfitted to the examples | Replace special cases with the principle behind them; add different test prompts |
| Model opens files that are not there | Paths went stale after a rename, or point outside the skill | Run the validator; keep every path relative to the skill directory |
| Reference files are never read | SKILL.md does not say when to open them | Name each file with its condition |
| Runs take much longer with the skill | The skill demands steps that add nothing | Find them in the transcript and cut them |
| Every run rewrites the same helper | Deterministic work left to the model | Bundle a script |
| Rigid, literal behaviour | A wall of capitalised MUST and NEVER | Replace volume with reasons |

## Project context files

A context file (AGENTS.md) is loaded in every session, so each line is paid for every time and a wrong line misleads every time. Keep it lean and true. Read `references/context-files.md` when creating one, when the agent keeps ignoring project conventions, or when asked to clean one up.

The rules in brief:

- It holds what the agent cannot infer from the code and needs on most tasks: exact commands, stack and versions, conventions that differ from the defaults, boundaries (always, ask first, never), and the traps that have already bitten.
- It leaves out what the code or the linter config already says, general advice, long explanations (link to them), and procedures needed only sometimes (make those skills).
- Every command in it has been run and every path in it exists. Recheck after refactors.
- Add a line when the agent makes the same mistake twice. Remove a line when it no longer changes behaviour.

## Done when

- The validator prints `OK` for the skill, or each remaining warning has a stated reason.
- The description states what and when, includes the user's real phrases and one "not for" clause, and is under about 700 characters.
- Every bundled file is named in SKILL.md with the condition for opening it, and every script has been run on a real input.
- At least two realistic prompts were run with and without the skill in fresh contexts, and the user saw both sets of outputs. If this was skipped, the hand-off says so.
- The transcripts show the model following the workflow without wasted steps.
- For a context file: every listed command was executed successfully and every listed path exists.
