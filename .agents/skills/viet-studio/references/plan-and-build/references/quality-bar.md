# Setting and keeping a quality bar

Read this when a project has no written bar, when the user wants standards "set up", when you need a threshold and nobody has a number, or when a check keeps getting silenced.

## Why write it down

When a person wrote all the code, reading it was the quality check. An agent can write more in an afternoon than anyone will read in a week, so the judgment has to live in checks that run around the work. Those checks need to exist, to carry numbers someone chose, and to run close enough to the edit that the author fixes its own output. A bar that lives only in a conversation is gone when the conversation ends.

Skip everything except the floor for spikes, one-off scripts, and prototypes with a lifetime of days.

## The file

One file at the repository root, `QUALITY-BAR.md` (template in `assets/quality-bar-template.md`), with four parts:

1. Floor: rules that need no tooling and always apply.
2. Enforced with numbers: one row per dimension, each naming the command that produces the verdict and where it runs. A number with no command behind it is a wish, not a rule.
3. Measured, not yet enforced: today's value and a direction (must not fall, must not grow).
4. Exceptions: id, rule, path, reason, owner, expiry.

Add one line to the project rules file: "Read QUALITY-BAR.md before writing code. Do not weaken it to make a change pass."

The file is the source of truth. Package scripts that run the checks are conveniences that mirror it; if they drift, the file wins, because it carries the reasons and its changes show up in review.

## Intake: detect, then four questions

Detect first and report in two lines: language and stack from the manifest, test runner, linters and their config, type checker, CI workflows, existing coverage output.

Then ask, one at a time, each with your guess and a default so that "no idea" still yields a working setup.

| # | Question | Default if unsure |
|---|---|---|
| 1 | Beyond the floor, which do you want enforced: coverage of new code, security scanning, performance budgets, accessibility, architecture boundaries? Say what each costs: performance and accessibility need a running URL; boundaries need a rules file | Coverage and security |
| 2 | When a check fails mid-task, block or warn? | Block on the floor; warn on the rest for the first two weeks, then block |
| 3 | Do you have target numbers, or should I measure today and hold that line? | Measure and hold |
| 4 | What is the slowest check you will tolerate before work is handed back? | 90 seconds at task end, no limit in CI |

Stop at four. A longer intake produces a configuration the user cannot explain and will not maintain.

With no user available, apply the floor, say that you did, and list the rest as a pending decision.

## Default thresholds

Chosen so most codebases pass on day one. State the number and its reason together; a threshold with no reason is deleted by the first person it blocks.

| Constraint | Default | Reason |
|---|---|---|
| Coverage of changed lines | at least 80% | Forces a test, still allows an untestable config line |
| Project coverage | today's value, must not fall | Needs no argument to adopt |
| Mutation score, if used | at least 60% to start | Typical for a suite never mutated before; 80% is mature |
| Dependency vulnerabilities | none at high or above | Lower severities are mostly noise |
| Static security findings | none at high or above | Same |
| LCP | at most 2500 ms | The "good" Core Web Vitals threshold |
| CLS | at most 0.1 | Same |
| Accessibility | zero critical or serious automated violations | Moderate and minor are often debatable |
| Exception lifetime | 90 days | Long enough to plan the fix, short enough to remember why |
| Ratchet tolerance | 0.5% | Absorbs drift when an unrelated file moves the number |

## Ratchets, when there is no number

Setting 80% coverage on a codebase at 62% produces a permanently red build and a team that learns to ignore red. Record where the project is today and refuse to get worse. Each check compares against the recorded value. When the value improves, update the record; when it drops, that is the finding. This is also the only defense against slow decay that no single test run can see.

## Which mechanism backs each dimension

Prefer the checker the ecosystem already uses over a hand-written one, so existing configuration keeps working. Confirm command names and flags against the installed version's help output before writing them into the bar.

| Dimension | Typical checker | Gate on | Needs |
|---|---|---|---|
| Types | the language's type checker (`tsc --noEmit`, `mypy`) | any error | nothing new |
| Lint | the project's existing linter config | any error | nothing new |
| Coverage | the test runner's coverage output | changed lines, by intersecting the coverage report with the diff | no second test run |
| Secrets | a secret scanner | any finding | redacted output |
| Dependencies | a vulnerability scanner over the lockfile | high or above | network |
| Static security | a rule-based code scanner | high or above | path-scoped runs |
| Page performance | a lab audit in a real browser | LCP, CLS | a running URL |
| Bundle size | a size budget tool | bytes per entry | a build |
| Accessibility | an automated rules engine in a real browser | critical and serious | a running URL |
| Architecture | a dependency rule checker | any violation | a rules file |
| Assertion strength | mutation testing | mutation score on changed files | minutes |

Things that go wrong in practice:

1. Secret scanners must run with output redaction. Otherwise the matched secret lands in the transcript, and from there in a summary or a commit message. Report the rule and the location, never the value.
2. Browser-based checks need something to load. If the project has no URL (a CLI, a library), drop the dimension instead of inventing a check that cannot run.
3. Scope expensive checks to the diff. Mutation testing a whole repository takes hours and gets switched off; on changed files it takes about a minute.
4. Do not run the suite twice to get coverage. Read the report the first run wrote.
5. Some scanners exit 0 when they find problems, and some report a crashed scan as an empty result. Parse the report and fail on: findings at or above the threshold, an empty or malformed report, and zero files scanned.

Prove every enforced row before trusting it: run its command against a deliberate violation and against a clean control. The violation must fail, the control must pass, and a broken scanner must fail too. For a severity threshold, also confirm that a finding below the threshold passes. Producing a report is not enforcing a number.

## Where each check runs

Running everything everywhere is the most common mistake. A check that stalls the loop gets turned off, and a disabled gate is worse than none because the bar still appears to exist.

| Stage | Runs | Budget |
|---|---|---|
| After an edit | types, lint, secrets, the floor, on changed files only | under about 5 seconds |
| Task end | related tests, coverage of changed lines | under about 90 seconds |
| Review | everything, plus the floor guard on the full diff | minutes |
| CI | full suite, dependency and security scans, ratchets | unlimited |
| Preview deploy | performance and accessibility | needs a URL |

Mirror the stages in package scripts so they run without an agent:

```json
{
  "scripts": {
    "check:fast": "tsc --noEmit && eslint .",
    "check:task": "npm run check:fast && vitest run --coverage",
    "check:full": "npm run check:task && node scripts/floor-guard.mjs"
  }
}
```

Two rules keep it tolerable: scope to the diff (coverage of changed lines is a number the author can move; project coverage is inherited), and let cost decide placement (anything over a few seconds leaves the edit loop).

## Guarding the bar

An agent that hits a red check rarely builds a clever loophole. It takes the cheapest road to green. The five moves to look for in a diff are listed in guide.md step 7, and `scripts/floor-guard.mjs` reports them. Copy the script into the project's `scripts/` directory if you want it in CI; add your stack's suppression, skip, and stub forms to its three patterns and leave the rest alone.

What the script reports:

| Finding | Meaning |
|---|---|
| `checker-silenced` | A suppression or scanner allow-comment was added |
| `test-skipped` | A skip, todo, or only marker was added in a test file |
| `test-deleted` | A test file was removed |
| `assertions-removed` | A surviving test file lost more assertion lines than it gained |
| `unfinished-work` | A not-implemented stub, an empty catch, or a TODO or FIXME was added |
| `bar-edited` | A rule line in the quality bar was removed or rewritten; a person decides whether it tightened or loosened |
| `exception-added` | A new exception row appeared |

It is deliberately shallow: it catches what a hurried author does, not what a determined one hides. A finding is a prompt to look, and silence is not proof.

### How much a check can be trusted

Rank checks by one question: could the author make this pass by writing code that does not work?

- External: a standards-based accessibility engine, a vulnerability database, a browser measuring real load. The author cannot argue with these.
- Project: lint rules and layer boundaries in a file a person owns.
- Suite: the project's own tests. The most useful day to day, and the only circular kind when the same author wrote both code and tests.

A bar made only of the third kind is weak. Include at least one external check.

## Three levels of teeth

1. Written only. The file exists and is read. Free, catches honest mistakes, relies on compliance.
2. Scripted. One command runs the fast checks, called after edits and in CI. Deterministic, no new dependency.
3. Tool-backed. A dedicated runner handling diff scoping, budgets, and ratchets.

Start at 1 on day one with the floor only, and add numbered dimensions as each tool is installed. Most projects should stop at 2. Consider 3 when the check-running shell passes about thirty lines.

## Warning signs

- A budget the codebase fails today, with no plan to reach it.
- A dimension with a number and no command.
- A hand-rolled checker where a standard one exists.
- Every rule judged by the project's own tests.
- The bar file changed in the same commit as the feature that was failing it.
- An exception with no owner, or an expiry more than a year out.
- A proposal to relax a threshold instead of fixing the code.
- Slow checks in the edit loop, and someone bypassing hooks.
- Nobody has opened the file since it was written.

## Bar is set up correctly when

- Every number has a reason beside it.
- The floor passes on the current codebase unchanged.
- Each chosen dimension has a command that runs today, and a stage where it runs.
- Each enforced command was shown to fail on a planted violation and pass on a clean control.
- At least one check is external.
- Measured-only metrics record today's value and a direction.
- Every exception has an owner and an expiry.
- The rules file points at the bar.
- A trial run on the current branch produces no failure the user disagrees with.
