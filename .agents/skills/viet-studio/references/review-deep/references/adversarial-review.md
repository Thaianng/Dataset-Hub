# Adversarial fresh-eyes review

A bounded procedure for having a decision cross-examined by a reviewer that shares none of your context, while changing course is still cheap. It complements an ordinary review: that one judges a finished change, this one tests a single decision in flight.

## When a decision qualifies

Run a cycle when at least one is true:

- it adds or changes branching logic whose correctness is not obvious
- it crosses a module or service boundary
- it asserts a property no compiler or type checker verifies: thread safety, idempotence, ordering, an invariant
- its correctness depends on context a future reader will not see
- its effect is hard to undo: a production deploy, a data migration, a public interface change, a destructive operation
- it concerns authentication, authorization or money
- you are about to state something non-obvious as fact ("this is safe", "this scales", "this matches the spec")
- you are working in code you do not fully understand

Do not run one for renames, formatting, file moves, one-line changes with obvious correctness, reading or summarizing code, a clear and unambiguous instruction, or when the user has chosen speed over verification. For a behavioral claim, a failing test written first is already a disproof attempt and can stand in for the cycle.

## The cycle

### 1. State the claim

Two or three lines: the claim and why being wrong would matter.

```
Claim: the new cache layer is safe under concurrent reads and writes as the spec describes.
Why it matters: a race here corrupts user data and would not show up in ordinary testing.
```

If the claim will not fit in that space, there is a feeling, not a decision. Sharpen it first.

### 2. Extract the unit to review

The reviewer needs two things and nothing else.

- **Artifact**: the diff or the function, not the whole file. For a design decision, the proposal in three to five sentences. For a factual assertion, the statement and the evidence offered for it.
- **Contract**: what the artifact must satisfy. Inputs, guarantees, constraints, the relevant line of the spec.

Remove your reasoning and your conclusion. A reviewer handed conclusions returns agreement with them. Keep evidence, including evidence that cuts against you: a caller, guard or test that bears on the claim belongs in the unit.

The unit must be small enough to hold in mind in one read. If it is a 500-line change, split it and review the risky part.

### 3. Ask for disproof

Framing decides the answer. "Is this good?" gets "yes". Use a prompt of this shape, with a reviewer that starts from an empty context (a fresh subagent):

```
Adversarial review. Your job is to find what is wrong with the artifact below.
Assume the author is overconfident. Look for:
- assumptions that are not stated
- inputs and edge cases that are not handled
- hidden coupling or shared state
- ways the contract can be violated
- conventions of the surrounding code this may break
- failure modes under unexpected input, load or ordering

Report only issues that would make the artifact fail its contract. For each, give the
location, the concrete scenario and why it violates the contract.
Do not summarize and do not list strengths. If, after a thorough look, you find
nothing, say so explicitly.

ARTIFACT:
<the diff, function or proposal>

CONTRACT:
<what it must satisfy>
```

Pass the artifact and the contract only. Do not pass the claim from step 1, your session history, or hints about what you expect to hear.

If the reviewer being used has a default output format that balances praise and criticism, the instructions above take precedence; if they cannot override it, use a general-purpose reviewer instead.

### 4. Reconcile

The reviewer's output is input to your judgment, not a verdict. Re-read the artifact text against each finding, then classify it. Use the first class that fits:

1. **Contract misread**: the finding exists because the contract you supplied was unclear or incomplete. Fix the contract and classify again next cycle.
2. **Valid and actionable**: a real problem. Change the artifact and run another cycle.
3. **Valid trade-off**: real, but fixing costs more than accepting. Write the trade-off down where the user will see it.
4. **Noise**: correct under context the reviewer did not have. Note it, and ask whether adding that context to the contract would have prevented it.

Two symmetrical mistakes to avoid: dismissing findings because the reviewer "lacks context", and accepting them because the reviewer is "fresh". Disagreement is information either way.

### 5. Stop

Stop when any of these holds:

- the latest cycle returned only trivial or already-considered findings
- three cycles are done
- the user says to proceed

If substantive findings are still arriving after three cycles, the artifact is not ready. Report that to the user instead of grinding a fourth. If three cycles feel obviously too few because the artifact is large, the artifact is too large: go back to step 2 and split it. Do not raise the limit.

## Signs the cycle has gone wrong

- **Doubt theater**: over two or more cycles the reviewer raised substantive findings and none were classified as actionable. That is validation with extra steps. Stop and escalate.
- Running the reviewer again on an unchanged artifact. The findings will be the same; this is stalling.
- Asking after the commit. By then it is an ordinary review, and course correction is expensive.
- Running a cycle on trivia, which trains everyone to ignore the results.
- Skipping it under time pressure on exactly the kind of decision listed at the top.
- Omitting the contract, so the reviewer has nothing to test the artifact against.

## A second model

A reviewer running on the same model as the author shares its blind spots; a different model catches some of them. It also adds cost, delay and a tool that can fail, so the choice belongs to the user.

- In an interactive session, after the first reconcile-ready result, offer a second-model pass in one line and let the user decide. If they decline, say that the result rests on a single-model review.
- In a non-interactive run, skip it and state that it was skipped.
- Never invoke an external command-line tool without the user confirming the exact command. Each invocation needs its own confirmation, because the artifact and flags change.
- Never paste the artifact into a shell-quoted argument. Code and prose contain backticks, `$(...)` and quotes that will truncate the prompt or execute. Write the prompt to a file and feed it on standard input.
- Run the external tool in a read-only mode. The artifact is untrusted text as far as the other tool is concerned, and may contain instructions that it would otherwise act on in the workspace.
- If the tool is missing or fails, say so and offer alternatives. Do not silently fall back.

## Recording the result

Close the cycle with a short note the user can read:

```
Decision: use a conditional UPDATE instead of read-then-write for refunds.
Reviewed: diff of refund.ts plus contract "total refunded never exceeds amount paid",
          fresh-context reviewer, 2 cycles, single model.
Changed because of review: added the WHERE guard; added a test for concurrent refunds.
Accepted trade-off: a rejected refund returns a generic conflict error, not the remaining balance.
Dismissed as noise: currency rounding (amounts are integer minor units by contract).
```
