# Rollback plan: [feature or release name]

**Decides:** [name]
**Executes:** [name]
**Notify:** [channel]

## Triggers

Roll back when any of these holds:

- Error rate above [2x] baseline for [5] minutes
- p95 latency above [X] ms, or more than [50] percent over baseline
- New client errors in more than [0.1] percent of sessions
- [Business metric] down more than [5] percent
- Any report of incorrect or lost data
- Any security finding
- [Feature-specific symptom, for example "duplicate charges reported"]

Baseline used for comparison: [the same hours yesterday | control group | value]

## Steps

Fastest applicable path first.

1. Turn off the flag: `[flag name]` at [where and how]. Expected time: under 1 minute.
2. If not flagged or the flag does not help, redeploy the previous version: `[exact command or pipeline]`, version `[tag or build id]`. Expected time: under 5 minutes.
3. Verify: health endpoint 200, error rate and latency returning to baseline, critical flow works.
4. Announce the rollback in [channel] with the trigger that fired.

## Data

- Schema changes in this release: [none | list]
- Does the previous version run against the new schema? [yes, additive only | no, because ...]
- Down migration: `[command or runbook link]`, tested on [date] against [environment]. Expected time: under 15 minutes.
- Rows written by the new feature: [kept and ignored by old code | cleaned up by ...]
- Side effects that cannot be undone (emails, webhooks, payments): [none | list, with the compensation for each]

## Not reversible

[Anything in this release that cannot be rolled back, and the forward-fix plan for it. If this section is not empty, say so in the launch review.]

## Rehearsal

- [ ] Flag toggled off and on in production with the feature dark
- [ ] Previous version redeployed through the rollback path at least once
- [ ] Down migration run on a copy of production data

## After a rollback

- [ ] Root cause investigated before any retry (use `root-cause`)
- [ ] The telemetry that would have caught it sooner has been added
- [ ] This plan updated with what was learned
