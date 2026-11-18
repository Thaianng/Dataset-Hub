# Review deep

A good review is a handful of findings the author can act on at once: each names the place, says what breaks and under which input, proposes the change, and is labelled so required work is distinguishable from taste. The usual ways it goes wrong: an approval with no sign the code was read; a long unlabelled list of style remarks that buries the one real bug; and findings that sound plausible but were never checked against the callers, guards and tests that already rule them out.

The approval standard: approve a change that clearly leaves the codebase better than it found it, even if it is not how you would have written it. Blocking on preference is as much a failure as waving through a bug.

## Workflow

### 1. Establish intent and size

Before reading code, answer: what is this change for, what spec or task does it implement, and what behavior should differ afterwards? If the description does not say, ask, or state the assumption you reviewed against.

Then look at the size.

| Changed lines | Verdict |
|---|---|
| About 100 | Reviewable in one sitting |
| About 300 | Fine if it is one logical change |
| About 1000 | Too large to review properly; ask for a split |

Exceptions: whole-file deletions and mechanical, tool-generated refactors, where the reviewer verifies intent rather than every line. Ways to split: stack small changes on each other; separate by file group; land shared code and stubs first, then consumers; or cut the feature into thin full-stack slices. A refactor mixed with a behavior change is two changes; ask for them separately.

Watch file size as well as diff size. A small diff that grows a file already near 1000 lines is a prompt to extract first and add second.

### 2. Read the tests first

Tests show what the author believes the change does. Check that they exist, assert behavior rather than internals, cover the edge and error cases, and have names that say what they verify.

Then test the tests by experiment instead of by reading: invert one condition the change adds (drop a negation, swap `&&` for `||`), run the suite, and restore the file. If the suite stays green, that is a finding: name the missing case. For how tests should be written, see `test-first`.

### 3. Walk the five axes

Go through each changed file with these questions. The list is deliberately weighted toward what reviewers miss.

**Correctness**
- Does it do what the task says, including for null, empty, boundary and duplicate inputs?
- Are error paths handled, or only the expected path? What happens on a partial failure halfway through?
- Any off-by-one, race, stale state, or ordering assumption between async steps?
- Is anything now unreachable or silently skipped?

**Readability**
- Can it be followed without the author explaining? Names that say what a thing holds; no nested ternaries; no cleverness that needs a pause.
- Is there a new conditional bolted onto an unrelated flow? That is a design problem, not a nit.
- Do the same conditionals on the same shape repeat? A model or a dispatcher is missing.
- Leftovers: unused variables, compatibility shims with no caller, commented-out code, `// removed` markers.

**Architecture**
- Does it follow an existing pattern, or introduce a new one, and if new, why?
- Does feature-specific logic leak into a shared module? Is there a near-duplicate of a helper that already exists?
- Does a refactor reduce the number of concepts a reader must hold, or only move them? If the count is unchanged it is not simpler.
- Are type boundaries explicit? Question `any`, casts, optional fields and silent fallbacks that paper over an unclear invariant.
- Is an abstraction earning its keep? Generalize at the third use, not the first.

**Security**
- Where does untrusted data enter in this change (request, upload, webhook, third-party response, model output, a path or argument written by another process), and is it validated at that boundary?
- Is authorization checked for the specific resource, not just that someone is logged in?
- Queries parameterized, output encoded, secrets absent from code and logs, errors generic to the client?
- For anything touching authentication, sessions, file paths, shell commands or child processes, query construction, server-side fetches, deserialization, dependencies, personal data or an LLM, read `references/security-checklist.md` before writing the security findings. Building the sign-in, upload or webhook code itself, or a security pass over a whole application, belongs to `secure-code`. The checklist is what turns "this looks injectable" into the specific fix.

**Performance**
- A query or request inside a loop? A list endpoint with no limit? Sequential awaits that could run together?
- Work on a hot path that grows with data size; a cache without a stated key and staleness rule.
- Performance claims need a measurement. From static reading, label a finding "potential impact", never as a number.
- For data access, caching, loading or rendering changes, read `references/performance-checklist.md`. React rendering specifics belong to `react-patterns`. Making something faster as a task of its own belongs to `perf-tuning`, and query plans, indexes and migrations to `db-craft`.

### 4. Validate every finding before reporting it

For each candidate, read the callers, guards and tests that reach the changed code. Drop the finding if they rule it out. This step is what separates a review from a list of suspicions.

- Separate defects the change introduces from ones already present in the base, and label the latter as pre-existing.
- If you could not verify something, say so and suggest how to check, instead of asserting it.
- Zero findings is a valid result. Do not invent one to look thorough.

### 5. Write the findings

Every finding has four parts:

```
[Required] src/orders/refund.ts:88
What:     refundOrder() reads order.total after the await on line 84, but a concurrent
          partial refund can change it in between.
Scenario: two refund requests for the same order within the same second both pass the
          balance check and together refund more than was paid.
Fix:      do the check and the update in one transaction with a row lock, or use a
          conditional update (WHERE refunded + :amount <= total).
```

A finding without a concrete scenario ("this could be a problem") is not ready; either find the input that breaks it or downgrade it to a question.

Label each one. Use these five labels and always write the label, since an unlabelled comment gets read as mandatory or as optional depending on the reader:

| Label | Meaning | Author action |
|---|---|---|
| Critical | Security hole, data loss, broken core behavior | Blocks merge |
| Required | Real defect, missing test, design that makes structure worse | Fix before merge |
| Optional | A better approach worth weighing | Author decides |
| Nit | Style or naming preference | May ignore |
| FYI | Context for later, no action | None |

Ordering and tone:

- Lead with correctness and security, then structural regressions and missed simplifications, then the rest. If there is one structural problem and ten nits, the structural problem is the review.
- Quantify where possible: "one query per row, so 200 queries for this page" rather than "could be slow".
- When flagging structure, name the move, not just the smell: replace a conditional chain with a lookup or dispatcher; collapse duplicate branches; separate orchestration from logic; move feature logic out of the shared module; reuse the existing helper; make the type boundary explicit; delete a pass-through wrapper; split the file.
- Do not soften a real defect into "might be a minor concern", and do not pad with praise. Mention what is done well when it is specific and true.
- Comment on the code, not the person.

Close with a verdict (approve or request changes), and a note of what you actually checked: tests read, suite run or not, mutation probe result, security or performance checklist walked.

### 6. Check the author's verification

Ask what was run: which tests, whether the build passed, whether the change was exercised by hand, and for UI changes whether there are before and after screenshots. A claim of "tested" with no command or output behind it is an open item. UI quality itself goes to `ui-audit`.

### 7. Resolve disagreement by rank

Technical facts and measurements outrank opinion; the project's style guide settles style; design questions are argued on engineering grounds; consistency with the codebase is a valid reason when it does not make things worse. If the author has context you lack and still disagrees, defer. "I'll clean it up later" is not a resolution unless a tracked follow-up exists.

## Reviewing dependencies

Adding one: does the existing stack already do this; how much does it weigh; is it maintained; any known advisories; is the license compatible? Prefer the standard library.

Upgrading one is a behavior change nobody on the team wrote. Read the changelog rather than trusting the version number, upgrade one package per change so a break has an obvious cause and a clean revert, review the lockfile diff (most changes are transitive), and let a green suite before and after decide. A bulk "bump deps" change with no changelog reading is a Required finding.

## Reviewing a plan

The same discipline applies before code exists. Treat the plan as the artifact and the goals and constraints as the contract, then look for: assumptions stated as facts, steps with no way to verify they worked, irreversible steps with no rollback, ordering that depends on something not yet built, and scope the task did not ask for. Each finding still needs a location (which step), a scenario (how it fails) and a proposed change.

## Simplifying without changing behavior

Use this when code works but is heavier than it needs to be, or when a review finding says so. When the cleanup is the task itself (dead code, unused dependencies, a cross-file refactor, splitting a large file), use `tidy-code`, which owns the scope, the safety net and the order of moves and comes back here for the pattern catalog. The test for every simplification: would someone new to the code understand the result faster?

Rules:

- Behavior stays identical: same outputs, same errors, same side effects in the same order. If existing tests need editing to pass, behavior changed.
- Understand before removing. Find what calls it and why it was written that way (history, a platform constraint, performance) before deciding the reason no longer holds.
- One simplification at a time, tests after each, so a failure points at one edit. Keep it in a separate change from feature work.
- Stay inside the code the task touched unless asked to go wider.
- Follow the project's conventions, not your own preferences; a restyle is churn, not simplification.
- Past roughly 500 lines of mechanical edits, write a codemod or script instead of editing by hand.

What to remove or flatten: nesting three or more levels deep (use guard clauses), functions over about 50 lines doing several jobs, nested ternaries, boolean flag parameters, wrappers that add nothing, single-implementation strategies and factories, duplicated blocks of five or more lines, comments that restate the code, dead code.

When not to: the code is already clear; you do not yet understand it; the simpler version is measurably slower on a hot path; the module is about to be rewritten; the helper you would inline gives a concept its name; the abstraction exists for testability; the "simplification" removes error handling.

For dead code found along the way, list it and ask before deleting; do not leave it and do not remove it silently.

The pattern catalog with before and after code is in `references/simplification-patterns.md`. Read it when doing a simplification pass or when a finding needs a concrete rewrite.

## Adversarial fresh-eyes review

Long sessions turn assumptions into facts without anyone noticing. For high-stakes decisions, get a reviewer that has none of your context and is asked to disprove, not to approve.

Use it when a decision asserts something the compiler cannot check (thread safety, idempotence, ordering), crosses a service boundary, is irreversible (migration, public API, production operation), touches auth or money, or sits in code you do not fully understand. Skip it for renames, formatting, one-line changes and clear instructions; doubting everything ships nothing.

The cycle, in brief:

1. Write the claim in two or three lines and why it matters. If you cannot, there is no decision yet.
2. Extract the smallest reviewable unit: the artifact (the diff, function or proposal) and the contract it must satisfy. Remove your reasoning; keep any evidence that cuts against you.
3. Give a fresh-context reviewer the artifact and contract with an instruction to find what is wrong. Do not pass your claim; a reviewer handed a conclusion tends to confirm it.
4. Reconcile each finding against the artifact text yourself. The reviewer lacks context and can be wrong; accepting everything is the same failure as ignoring everything.
5. Stop when findings turn trivial or after three cycles. Substantive findings still arriving on the third cycle are information about the artifact; take it to the user.

Read `references/adversarial-review.md` before running a cycle; it has the reviewer prompt, the classification order for findings, and the rules for involving a second model.

## Review your own work before handing it over

Before saying a task is done, read your full diff top to bottom as if someone else wrote it.

- Every changed line serves the task. Remove debug output, stray edits, commented-out code and files added by accident.
- Run the five axes on it, briefly. Authors miss their own assumptions; look hardest where you felt most sure.
- The tests you claim pass were run after the last edit, and you have the output.
- No secrets in the diff. `git diff --cached -i -G'password|secret|api_key|token' --name-only` lists files to look at without printing values.
- Anything now unused because of your change is listed for removal.
- The description stands alone: an imperative first line that says what changes ("Add row lock to refund"), then what and why, and any known shortcomings. "Fix bug" and "Phase 1" say nothing.
- State what you did not verify.

## Reference files

- `references/security-checklist.md`: trust boundaries and threat questions, then checks by area with concrete values. Read it when the change touches input handling, auth, sessions, files, outbound requests, dependencies, personal data or LLM features, or when asked for a security review.
- `references/performance-checklist.md`: thresholds, backend and frontend checks, caching rules, and the keep-or-revert rule for optimizations. Read it when the change touches queries, caching, loading or rendering, or makes a performance claim.
- `references/simplification-patterns.md`: catalog of simplification moves with code. Read it for a simplification pass.
- `references/adversarial-review.md`: the full doubt cycle. Read it before spawning a fresh-context reviewer.

## Done when

- Intent is stated and the change was reviewed against it.
- Every finding has a location, a concrete failure scenario, a suggested fix and a label, and was checked against callers, guards and tests.
- Pre-existing defects are marked as such.
- Findings are ordered by leverage and end in a verdict.
- The report says what evidence backs it: tests run, mutation probe, checklists walked, anything not verified.
- For a simplification: existing tests pass unmodified and each step was its own tested edit.
- For your own work: the full diff was read, and the verification output is attached.
