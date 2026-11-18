# Ship safely

A good release is small, reversible and observable: you can say what changed, see whether it works for real users, and undo it in minutes. Releases go wrong when those three properties are assumed instead of built: a large mixed change nobody can review, a deploy with no way back, and a first report of failure that comes from a user.

Smaller and more frequent is safer, not riskier. A deploy with three changes is easier to diagnose than one with thirty.

## Workflow

Work through the stages in order. Each ends with something you can show.

| Stage | Do | Evidence |
|---|---|---|
| 1. Commit | One logical change per commit, on a short-lived branch | `git log --oneline` reads as a sequence of steps |
| 2. Pull request | Small, single-purpose, with a change summary | Diff under about 300 lines, or split |
| 3. CI | All gates pass in order; nothing skipped or disabled | A green run on the exact commit being shipped |
| 4. Instrument | Telemetry that answers the on-call questions | An induced failure found from telemetry alone |
| 5. Harden | Threat model, then the security checklist | Checklist walked, audit output clean or triaged |
| 6. Document | ADR for costly-to-reverse decisions, changelog entry, updated docs | Files in the same PR as the change |
| 7. Plan the way back | Written rollback plan with numeric triggers | The plan, with the rollback step tested or dry-run |
| 8. Roll out | Flag off, then team, canary, steps to 100 percent | Metrics compared to baseline at each step |
| 9. Verify and clean up | First-hour checks, then remove the flag | Health, error rate, latency, a manual pass of the critical flow |

Scale the ceremony to the risk: a copy fix needs stages 1 to 3 and a look at the result; anything touching auth, payments, data shape or shared infrastructure needs all nine. Deciding to skip a stage is fine. Forgetting it is not.

## 1. Commits and branches

- **Atomic commits.** Each does one logical thing and leaves the tests passing. Implement a slice, test it, commit, continue. If the next change breaks something, you lose one increment, not the afternoon.
- **Keep concerns apart.** Formatting, refactors and behavior changes go in separate commits, ideally separate PRs, because a reviewer cannot see a one-line behavior change inside 400 lines of renames.
- **Messages explain why.** `type: summary` on the first line (`feat`, `fix`, `refactor`, `test`, `docs`, `chore`), then a body with the reason and anything surprising. The diff already says what changed.

```
fix: reject expired reset tokens before hashing

Expired tokens were hashed and compared, which cost 200 ms per request and
let an attacker probe token validity by timing. Check expiry first.
```

- **Trunk-based by default.** Branch from the main branch, merge back within one to three days, delete the branch. Work that takes longer goes in behind a flag, because every day a branch lives it accumulates merge risk.
- **Before each commit:** read `git diff --staged`, and run `git diff --staged -i -G'password|secret|api_key|token' --name-only`, which lists file names without printing values. Any output means look before committing.
- **Never force-push a shared branch.** Never commit build output, dependencies or `.env` files. When git is already in a state nobody wanted (a conflict, a commit on the wrong branch, a committed secret), use `git-recover`.

## 2. Pull requests

| Size | Verdict |
|---|---|
| About 100 lines | Ideal: reviewed properly, trivial to revert |
| About 300 lines | Acceptable for one logical change |
| About 1000 lines | Split before asking for review |

Split by layer (schema, then API, then UI), by vertical slice, or by separating the mechanical part (rename, move, codemod) from the meaningful part. Put this summary in the description:

```
Changes made:
- src/routes/tasks.ts: validation middleware on POST
- src/lib/validation.ts: TaskCreateSchema

Deliberately not touched:
- src/routes/auth.ts: same gap, out of scope, tracked separately

Concerns:
- Schema rejects unknown fields. Confirm no client sends extras.
```

The "not touched" section shows scope discipline and catches wrong assumptions early. For the review itself, use `review-deep`.

## 3. CI gates

Order gates cheapest first so failures surface in seconds, not minutes:

```
lint and format -> type check -> unit tests -> build -> integration tests -> end-to-end -> dependency audit -> bundle size
```

- No gate is skipped. If lint fails, fix the code, not the rule. If a test fails, fix the cause, not the test. A flaky test is a bug to fix, not a button to press again.
- CI runs on every PR and on every push to the main branch, and a failure blocks the merge (required checks, no force-push to main).
- CI holds no production secrets. Test credentials come from the CI secret store even for throwaway databases.
- Keep the pipeline under 10 minutes. Past that, people batch changes to avoid it, which defeats the purpose.
- When CI fails, feed the exact failure output back into the fix, reproduce locally, and push only after it passes locally.

Read `references/git-and-ci.md` for a full pipeline, the order to apply speed-ups, and release tagging. A starting pipeline is at `assets/ci.yml`.

## 4. Observability

Write telemetry with the feature, the way you write tests. Start from questions, not from signals:

```
Feature: checkout payment retry
On-call will ask:
1. What share of payments succeed first time, and after retry?
2. When one fails for good, why: provider error, timeout, validation?
3. Is the provider slower than usual?
```

Every signal you add must answer one of them. Metrics say that something is wrong, traces say where, logs say why.

```typescript
// Wrong: prose. Cannot be filtered, counted or correlated.
logger.info(`Payment ${id} failed for user ${userId} after ${n} retries`);

// Right: a stable event name and fields.
logger.warn({ event: 'payment_failed', paymentId: id, provider: 'stripe', errorCode: err.code, attempt: n });
```

- **A correlation ID on every line**, created or accepted at the edge and passed to every outbound call and queue message. When several entry points (scheduler, endpoint, manual run) write to one log, also stamp which entry point started the run.
- **Never log secrets, tokens or raw personal data.** Allowlist fields; do not log whole request bodies.
- **Metrics:** rate, errors and duration for every endpoint and every external dependency; utilization, saturation and errors for queues and pools. Latency is a histogram read at p50, p95 and p99, never an average.
- **Labels come from small fixed sets** (route template, status class, provider). A user ID, raw URL or error message as a label creates a time series per value and takes the metrics backend down.
- **Alerts page on symptoms users feel** (error rate over 1 percent for 5 minutes, p99 over 2 seconds, queue age over 10 minutes), not on causes (CPU at 85 percent, one restart). Each alert is actionable, links to a runbook, has a threshold justified by data, and is one of two severities: page or ticket.

Read `references/observability.md` when adding telemetry or alerts; it has the full checklist, runbook format and the pre-launch gate.

## 5. Security before launch

Spend five minutes on a threat model first: where does untrusted data cross into the system (requests, uploads, webhooks, third-party responses, model output, values written by other processes), what is worth stealing or breaking, and how would you misuse the feature? Then check the non-negotiables:

- Input validated at the boundary; queries parameterized; output encoded by the framework
- Authorization checked per resource on every request, not only authentication
- Sessions in `httpOnly`, `secure`, `sameSite` cookies; passwords hashed with bcrypt at 12 rounds or more, scrypt or argon2
- Security headers set; CORS limited to named origins
- Rate limits on auth endpoints (about 10 attempts per 15 minutes), counted in a shared store when more than one instance serves traffic
- No secrets in code or history. A secret that reached a remote is compromised: rotate it first, then clean history
- Dependency audit run against the committed lockfile; critical and high findings triaged by reachability (changing the versions is `upgrade-deps`)
- Errors returned to users carry no stack traces or internals

Stop and ask a person before changing auth flows, CORS, rate limits, upload handling, permissions or what personal data is stored. Read `references/security-hardening.md` and walk its checklist for anything that handles input, auth, files, outbound fetches, personal data or model output. Designing and building those pieces is `secure-code`; this section is the check before launch.

## 6. Docs and decisions that ship with the change

- **ADR** for a decision that would be expensive to reverse: a framework, a data model, an auth strategy, an API style, a hosting choice. Follow the repository's existing ADR location, numbering and headings if it has any; otherwise use `assets/adr-template.md` under `docs/decisions/`. Never delete or rewrite an accepted ADR; supersede it with a new one.
- **Changelog entry** written in the same change, phrased around user impact and grouped as Added, Changed, Fixed, Deprecated, Removed, Security. A changelog is not the commit log.
- **Version bump matches the change:** breaking is major, additive is minor, fix is patch. If consumers could observe the behavior change, it is breaking whatever the diff size. Tag the release and derive the version from the tag.
- **Comments say why,** and record known gotchas where they bite. Delete commented-out code; history keeps it.

Read `references/docs-and-decisions.md` for when to write an ADR, README contents, and how to tell whether a doc has gone stale. For the prose itself, use `plain-writing`.

## 7 and 8. Rollback plan, then rollout

Write the rollback plan before deploying, with numbers:

| Metric | Advance | Hold and investigate | Roll back |
|---|---|---|---|
| Error rate | Within 10 percent of baseline | 10 to 100 percent above | More than 2x baseline |
| p95 latency | Within 20 percent of baseline | 20 to 50 percent above | More than 50 percent above |
| Client JS errors | No new error types | New errors in under 0.1 percent of sessions | In more than 0.1 percent |
| Business metric | Flat or better | Down less than 5 percent | Down more than 5 percent |

Roll back at once on any data integrity problem or security finding. Know how long each path takes: a flag in under a minute, a redeploy of the previous version in under five, a database rollback in under fifteen.

Rollout sequence:

1. Deploy to staging; run the full suite and a manual pass of the critical flows.
2. Deploy to production with the flag off; confirm health and no new errors.
3. Enable for the team; watch for 24 hours.
4. Canary at 5 percent; compare to baseline for 24 to 48 hours.
5. Go to 25, 50, then 100 percent, checking the table at each step.
6. Watch for a week, then remove the flag.

Flags decouple deploying from releasing. Each one has an owner and an expiry date, is removed within two weeks of full rollout, is tested in both states, and is never nested inside another flag. Schema changes are deployed separately from the code that needs them (expand and contract; see `api-contracts`).

If the service has an error budget, it gates the release: over 20 percent remaining, ship normally; 0 to 20 percent, slow rollouts and no high-risk changes; exhausted, stop feature work and fix reliability. Burning budget faster than baseline during a canary is a hold signal even when the table is green.

Read `references/rollout-and-rollback.md` when planning a deploy. Fill in `assets/launch-checklist.md` and `assets/rollback-plan.md` for anything beyond a trivial change.

## 9. First hour after launch

1. Health endpoint returns 200.
2. No new error types in the error tracker.
3. Latency matches baseline.
4. Walk the critical user flow by hand in production.
5. Logs are flowing and readable.
6. The rollback path still works (dry run if possible).

Someone watches for that hour. Do not ship and leave.

## Red flags

- Commit messages like "fix", "update", "wip"; formatting mixed with behavior
- A branch more than a few days old; a PR over 1000 lines
- A test, lint rule or CI gate disabled to get to green
- A feature with retries, queues or external calls and no new telemetry
- Alerts that fire daily and get acknowledged without action
- A deploy with no written rollback, or a migration with no down path
- A flag with no owner or expiry
- Everything released to everyone at once
- A breaking change under a minor or patch version
- Shipping late on a Friday, or with nobody watching

## Done when

- History is a sequence of atomic commits with messages that explain why, and the PR is small and single-purpose
- CI is green on the shipped commit with no gate skipped
- The on-call questions are written down and each has a signal; an induced failure was located from telemetry alone
- The security checklist was walked and its findings fixed or recorded with a reason
- ADR, changelog and docs changed in the same PR as the code
- A rollback plan with numeric triggers exists and its mechanism was exercised
- The rollout reached 100 percent through stages, the first-hour checks passed, and the flag has a removal date
