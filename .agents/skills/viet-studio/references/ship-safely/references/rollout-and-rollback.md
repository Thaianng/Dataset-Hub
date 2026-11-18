# Rollout, rollback and launch readiness

Every launch should be reversible, observable and incremental. This file covers the gates before the deploy, the staged rollout, the decision thresholds, and the way back.

## Definition of done comes first

Before the launch checklist, the change itself must be finished. This bar is the same for every change and is not renegotiated under deadline pressure.

| Area | Bar |
|---|---|
| Correctness | Acceptance criteria met; verified at runtime, not only compiled; new behavior covered by a test that fails without the change; edge cases and error paths handled |
| Quality | No dead code, debug output or commented-out blocks; scoped to the task with no unrelated refactors; lint and format pass |
| Integration | Works with the rest of the system; migrations, configuration and flags accounted for; backward compatibility considered for any public interface |
| Documentation | Public interfaces and user-facing behavior documented; decisions worth keeping recorded; docs describe the current state, not the history of the change |
| Ship-readiness | Security reviewed where input, auth or data is involved; telemetry on new critical paths; a rollback path for anything risky; a person has approved |

"Tests pass" is not a synonym for done. Neither is "it's done, I just haven't run it".

## Pre-launch gates

The fillable version is `assets/launch-checklist.md`. The reasoning behind the less obvious items:

- **Build with no warnings.** Warnings that are always present hide the new one that matters.
- **No leftover `console.log` or resolved-later TODOs** in production paths. They leak data and signal unfinished work.
- **Environment configuration is in code or a managed store,** not set by hand from memory. Hand-set configuration is the usual reason staging passes and production fails.
- **Migrations are applied or staged, and reversible.** A migration with no tested down path makes the deploy irreversible.
- **A health endpoint exists** and checks real dependencies cheaply. It is the first thing verified after deploy and what an automated rollback keys on.
- **Core Web Vitals in the "good" range** for user-facing pages: LCP at or under 2.5 s, INP at or under 200 ms, CLS at or under 0.1, measured at the 75th percentile.
- **No N+1 queries on critical paths; indexes exist for the queries that run.** These pass every test with ten rows and fail in production with ten thousand.
- **Accessibility:** keyboard reaches everything, contrast meets 4.5:1 for text, focus is managed in dialogs, form errors are tied to their fields, automated checks are clean. For a full pass, use `ui-audit`.

## Feature flags

A flag separates deploying code from releasing behavior. It lets incomplete work merge early, lets you turn a feature off without a deploy, and lets you expose it to a fraction of users.

```typescript
if (flags.isEnabled('new-checkout', { userId })) {
  return renderNewCheckout();
}
return renderLegacyCheckout();
```

Lifecycle:

1. Deploy with the flag off. The code is in production and inert.
2. Enable for the team. Real environment, real data, friendly users.
3. Canary, then stepped rollout.
4. Monitor at each step.
5. Remove the flag and the dead path.

Rules:

- Every flag has an owner and an expiry date set at creation.
- Remove it within two weeks of reaching 100 percent. A permanent flag is configuration; move it there deliberately or delete it.
- Do not nest flags. Two nested flags are four states and three of them are untested.
- CI exercises both states.
- The default when the flag service is unreachable is the old behavior.
- Evaluate the flag once per request or session and pass the result down, so one user does not see both paths in one interaction.

## Rollout sequence

| Step | Audience | Watch for | Duration |
|---|---|---|---|
| 1 | Staging | Full test suite, manual pass of critical flows | Until clean |
| 2 | Production, flag off | Deploy health, no new errors | Minutes |
| 3 | Team | Real usage, anything surprising | 24 hours |
| 4 | Canary, 5 percent | Error rate, latency, business metrics against baseline | 24 to 48 hours |
| 5 | 25 percent, then 50 percent | Same comparison at each step | Hours to a day each |
| 6 | 100 percent | Same, plus support channels | One week, then remove the flag |

Shorten the durations for low-risk changes and small audiences; do not shorten the sequence. Each step must be able to return to the previous percentage.

Pick the baseline before starting: the same metric over the same hours of the previous day or week, or the control group running the old path. Without a baseline, "looks fine" is all you have.

## Decision thresholds

| Metric | Advance | Hold and investigate | Roll back |
|---|---|---|---|
| Error rate | Within 10 percent of baseline | 10 to 100 percent above baseline | More than 2x baseline |
| p95 latency | Within 20 percent of baseline | 20 to 50 percent above | More than 50 percent above |
| Client JavaScript errors | No new error types | New errors in under 0.1 percent of sessions | New errors in over 0.1 percent of sessions |
| Business metrics | Flat or positive | Down under 5 percent (may be noise) | Down over 5 percent |

Roll back immediately, without waiting on the table, when:

- data is being written incorrectly or lost
- a security problem is found
- user reports spike

Rolling back is the normal, responsible outcome of a failed step. Decide the triggers before the deploy so that nobody has to argue for a rollback while the error graph climbs.

## Error budget as a release gate

If the service has an objective (say 99.9 percent of requests succeed), the budget is the allowed failures in the window. Use what remains as an objective gate:

| Budget remaining | Policy |
|---|---|
| Over 20 percent | Ship normally, monitor closely |
| 0 to 20 percent | Slow rollouts only; no high-risk changes |
| Exhausted | Stop feature work; reliability only |
| Reset | Resume, with the fix that recovered it kept |

Watch the burn rate, not only the current error rate. A canary that consumes budget faster than the baseline pace is a hold signal even when each threshold above reads green.

## Rollback

### Mechanisms, fastest first

| Mechanism | Time | Use when |
|---|---|---|
| Turn the flag off | Under 1 minute | The change is behind a flag |
| Redeploy the previous version | Under 5 minutes | The change is not flagged, or the flag path is itself broken |
| Revert commit and deploy | The length of the pipeline | The previous artifact is unavailable |
| Database rollback | Under 15 minutes if rehearsed | A migration must be undone |

Prefer redeploying a known-good artifact over building a revert under pressure. Keep at least the previous artifact deployable.

### Data makes rollback hard

Reverting code does not revert data. Before deploying, answer:

- Does the old code still work against the new schema? If the deploy added columns or tables only, yes. If it dropped or renamed anything, the deploy is not reversible; that is why destructive schema steps ship alone, later (expand and contract; see `api-contracts`).
- What happens to rows the new feature wrote? State whether they are kept, ignored by old code, or cleaned up, and how.
- Is the down migration written and run at least once on a copy?
- Are there side effects outside the database (emails sent, webhooks fired, payments captured) that cannot be undone, and what is the compensation?

### The written plan

Use `assets/rollback-plan.md`. It has four parts: numeric triggers, the exact steps with commands, the data considerations above, and the expected time per mechanism. Name who decides and who executes.

Exercise the mechanism before you need it: flip the flag off and on in production with the feature dark, or redeploy the current version through the rollback path.

## After the deploy

First hour, in order:

1. Health endpoint returns 200.
2. Error tracker shows no new error types.
3. Latency dashboards show no regression.
4. Walk the critical user flow manually in production.
5. Logs are arriving, structured and readable.
6. The rollback mechanism is confirmed ready.

Then:

- Keep watching at each rollout step, and for a week after 100 percent.
- Remove the flag and the old path; delete the dashboards and alerts that only existed for the rollout.
- If anything went wrong, write down what the telemetry failed to show and fix that before the next launch.

## What to monitor

| Layer | Signals |
|---|---|
| Application | Error rate overall and per endpoint; latency p50, p95, p99; request volume; key business metrics |
| Infrastructure | CPU and memory; database connection pool usage; disk; queue depth and age |
| Client | LCP, INP, CLS; JavaScript errors; API error rate as seen by the client; page load time |

Report client-side render errors from an error boundary and server errors from a last-resort handler, both with enough context to find the request (route, user or session identifier, correlation ID), and return a generic message to the user.

## Red flags

- No written rollback, or a rollback that has never been exercised
- No error reporting or dashboards in production before the launch
- One step from 0 to 100 percent
- A schema change and the code that depends on it in the same deploy
- Production configured by hand
- Nobody watching the first hour
- Feature work continuing unchanged with the error budget spent
- "It works in staging" offered as evidence about production
